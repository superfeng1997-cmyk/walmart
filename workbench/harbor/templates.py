"""One source for CSV template downloads, the packaged files and the offline demo."""

import base64
import csv
import io
from functools import cache
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .imports import SPECS, Invalid, parse


def content(kind):
    _, header, _, sample, _ = SPECS[kind]
    return f"{header}\n{sample}\n"


def specs():
    return {
        key: dict(
            label=label,
            fields=fields,
            keys=keys,
            sample=sample,
            example=next(csv.reader([sample])),
            notes=notes,
        )
        for key, (label, fields, keys, sample, notes) in SPECS.items()
    }


def archive():
    """Stable timestamps let users compare the shipped bundle with the in-app download."""
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as z:
        for kind in SPECS:
            info = ZipInfo(f"{kind}.csv")
            info.external_attr = 0o100644 << 16
            z.writestr(info, content(kind).encode("utf-8-sig"), compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


@cache
def encoded_archive():
    return base64.b64encode(archive()).decode("ascii")


@cache
def sample_record(kind):
    return parse(kind, content(kind))[0]


def exclude_sample(kind, rows):
    """Compare every converted field. An example SKU alone must never drop an edited row."""
    sample = sample_record(kind)
    if sample not in rows:
        return rows, False
    if len(rows) == 1:
        raise Invalid("文件里只有模板示例。请保留第一行表头，用实际数据替换第二行示例后再上传。")
    return [r for r in rows if r != sample], True


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[1] / "templates"
    folder.mkdir(exist_ok=True)
    for kind in SPECS:
        (folder / (kind + ".csv")).write_bytes(content(kind).encode("utf-8-sig"))
