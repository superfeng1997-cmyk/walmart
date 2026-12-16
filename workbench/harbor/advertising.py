"""Read-only Walmart Connect Sponsored Search partner checks. No reporting jobs or writes."""

import base64
import platform
import re
import sys
import time
from dataclasses import replace
from datetime import date
from uuid import uuid4

import httpx

from .connections import Advertiser, credential
from .db import stamp
from .imports import Invalid

ROOT = "https://developer.api.walmart.com/api-proxy/service/WPA/Api/v1/"
INTEL_MAC = sys.platform == "darwin" and platform.machine() == "x86_64"


def _signer(pem):
    """Use the provider shipped for this interpreter. Both sign RSA PKCS#1 v1.5 / SHA-256."""
    unreadable = "无法读取私钥。请使用与登记公钥对应的未加密 RSA 私钥 PEM 文件。"
    weak = "请使用至少 2048 位的 RSA 签名私钥。"
    if INTEL_MAC:
        # cryptography no longer publishes wheels for macOS x86_64.
        from Cryptodome.Hash import SHA256
        from Cryptodome.PublicKey import RSA
        from Cryptodome.Signature import pkcs1_15

        try:
            key = RSA.import_key(pem.strip().encode("ascii"))
        except (ValueError, TypeError, IndexError):
            raise Invalid(unreadable) from None
        if not key.has_private() or key.size_in_bits() < 2048:
            raise Invalid(weak)
        return lambda message: pkcs1_15.new(key).sign(SHA256.new(message))

    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    try:
        key = serialization.load_pem_private_key(pem.strip().encode("ascii"), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise Invalid(unreadable) from None
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise Invalid(weak)
    return lambda message: key.sign(message, padding.PKCS1v15(), hashes.SHA256())


def account(advertiser_id, consumer_id, token, version, pem):
    advertiser_id = advertiser_id.strip()
    if not re.fullmatch("[1-9][0-9]{0,17}", advertiser_id):
        raise Invalid("请填写数字格式的广告主 ID，可在 Walmart Connect 中查看。")
    consumer_id = credential(consumer_id)
    version = version.strip()
    if not re.fullmatch("[1-9][0-9]{0,5}", version):
        raise Invalid("请填写广告平台签发的密钥版本号。")
    value = token.strip()
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    if not 1 <= len(value) <= 8192 or not re.fullmatch(r"[\x21-\x7e]+", value):
        raise Invalid("请填写 Walmart Connect 的 Bearer Token。")
    if not 100 <= len(pem) <= 32768 or not pem.strip().startswith("-----BEGIN "):
        raise Invalid("请选择 PEM 格式的 RSA 私钥文件。")
    return Advertiser(advertiser_id, consumer_id, value, version, _signer(pem))


def headers(auth):
    ts = str(time.time_ns() // 1_000_000)
    message = f"{auth.consumer_id}\n{ts}\n{auth.version}\n".encode("ascii")
    signed = auth.sign(message)
    return {
        "Accept": "application/json",
        "Authorization": "Bearer " + auth.token,
        "WM_CONSUMER.ID": auth.consumer_id,
        "WM_CONSUMER.intimestamp": ts,
        "WM_SEC.KEY_VERSION": auth.version,
        "WM_SEC.AUTH_SIGNATURE": base64.b64encode(signed).decode("ascii"),
        "WM_QOS.CORRELATION_ID": str(uuid4()),
    }


def read(auth, *, campaigns=False):
    url = ROOT + ("campaigns" if campaigns else "latestReportDate")
    params = {"advertiserId": auth.advertiser_id} if campaigns else {}
    try:
        with httpx.Client(timeout=25, trust_env=False, follow_redirects=False) as client:
            response = client.get(url, headers=headers(auth), params=params)
        if response.status_code != 200:
            explanation = {
                401: "核对 Consumer ID、Token、私钥、密钥版本和本机时间",
                403: "核对 Sponsored Search 的授权、广告主和读取范围",
                429: "请求过于频繁，请稍后再试",
            }.get(response.status_code, "核对账户类型、接口版本及读取权限")
            raise Invalid(f"Walmart Connect 返回 HTTP {response.status_code}，{explanation}。")
        return response.json()
    except httpx.HTTPError:
        raise Invalid("无法连接 Walmart Connect，请检查网络后重试。") from None
    except Invalid:
        raise
    except (ValueError, TypeError):
        raise Invalid("未收到可识别的广告响应，请核对签名设置和账号权限。") from None


def verify(auth):
    data = read(auth)
    try:
        latest = date.fromisoformat(data["latestReportDate"]).isoformat()
    except (ValueError, TypeError, KeyError):
        raise Invalid("未获取到最新报表日期，请核对广告报表读取权限。") from None
    return replace(auth, verified=stamp(), latest=latest)


def campaign_count(auth):
    data = read(auth, campaigns=True)
    if not isinstance(data, list) or any(
        not isinstance(c, dict)
        or str(c.get("advertiserId")) != auth.advertiser_id
        or not c.get("campaignId")
        for c in data
    ):
        raise Invalid("未能核实广告主身份。请检查 Advertiser ID 及活动读取权限。")
    return len(data)
