"""Bounded local reading of Walmart CSV/TSV, XLSX and one-file ZIP exports."""

import base64
import binascii
import csv
import io
import re
import zipfile
from datetime import date, datetime
from itertools import islice

from .imports import Invalid

MAX_BYTES = 10 * 1024 * 1024
MAX_COLUMNS = 250
MAX_ROWS = 50_000


def cell(value):
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def delimited(raw):
    try:
        encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        text = raw.decode(encoding)
    except UnicodeError:
        raise Invalid(
            "无法识别文件编码。请使用原始 CSV、TSV 或 XLSX，旧版 XLS 请另存为 XLSX。"
        ) from None
    if "\0" in text:
        raise Invalid("无法识别此文件，请核对下载格式。")
    sample = text[:16_384].splitlines()[:24]
    if not sample:
        raise Invalid("文件没有数据。")
    delimiter = max([",", "\t", ";"], key=lambda c: max(line.count(c) for line in sample))
    yield from csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)


def workbook(raw):
    # read_only avoids evaluating formulae or materialising a full worksheet.
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        sheets = [s for s in wb.worksheets if s.sheet_state == "visible"]
        if len(sheets) != 1:
            raise Invalid("请保留一个可见的数据工作表，或将目标工作表另存为 CSV。")
        sheet = sheets[0]
        if (sheet.max_column or 0) > MAX_COLUMNS or (sheet.max_row or 0) > MAX_ROWS + 25:
            raise Invalid("工作表过大，请删除空白格式区域并按日期拆分。")
        # Ignore stale dimension hints in generated XLSX exports.
        sheet.reset_dimensions()
        for row in sheet.iter_rows():
            if any(c.data_type in ("f", "e") for c in row):
                raise Invalid("请上传原始数据，或将 Excel 中的公式和错误值整理为数值。")
            yield [c.value for c in row]
    finally:
        wb.close()


def file_rows(raw):
    if not raw.startswith(b"PK"):
        yield from delimited(raw)
        return
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = [i for i in archive.infolist() if not i.is_dir()]
        if len(files) > 256 or sum(i.file_size for i in files) > 48 * 1024 * 1024:
            raise Invalid("压缩文件展开后过大，请按日期拆分。")
        if any(i.flag_bits & 1 or i.filename.lower().endswith("vbaproject.bin") for i in files):
            raise Invalid("不支持加密或含宏的文件。")
        if "xl/workbook.xml" in archive.namelist():
            yield from workbook(raw)
            return
        files = [f for f in files if not f.filename.startswith("__MACOSX/")]
        if len(files) != 1 or not re.search(r"\.(csv|txt|tsv|xlsx)$", files[0].filename, re.I):
            raise Invalid("ZIP 只支持单份 CSV、TSV 或 XLSX。请解压后选择目标报表。")
        if files[0].file_size > MAX_BYTES:
            raise Invalid("ZIP 中的报表超过 10 MB，请按日期拆分。")
        single = archive.read(files[0])
        if single.startswith(b"PK"):
            with zipfile.ZipFile(io.BytesIO(single)) as inner:
                if "xl/workbook.xml" not in inner.namelist():
                    raise Invalid("请先解压嵌套的 ZIP 文件。")
            yield from file_rows(single)
        else:
            yield from delimited(single)


def read_sheet(encoded):
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise Invalid("无法接收报表文件，请重新选择文件。") from None
    if len(raw) > MAX_BYTES:
        raise Invalid("报表过大，请按日期拆分到每份 10 MB 以内。")
    result = []
    size = 0
    cells = 0
    try:
        for line, row in enumerate(islice(file_rows(raw), MAX_ROWS + 26), 1):
            cells += len(row)
            if len(row) > MAX_COLUMNS or cells > 2_500_000 or line > MAX_ROWS + 25:
                raise Invalid("报表过大，请按日期拆分。")
            row = [cell(c) for c in row]
            size += sum(map(len, row))
            if size > 30 * 1024 * 1024:
                raise Invalid("报表内容过多，请按日期拆分。")
            if any(row):
                result.append((line, row))
    except Invalid:
        raise
    except Exception:
        # Malformed zip, XML, numeric data or invalid workbook. Keep file data out of errors.
        raise Invalid("无法打开文件，请检查 CSV 的分隔符、引号或 XLSX 工作表格式。") from None
    if len(result) < 2:
        raise Invalid("文件中没有数据行。")
    return result
