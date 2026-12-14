"""쿠팡 파트너스 Open API 호출 (wooafamily/collect/deal/coupang_links.py 에서 필요한 부분만 옮김).
키는 환경변수 COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 를 쓰고, 없으면 PC의 wooafamily/.env.local 을 읽는다."""
import hashlib
import hmac
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HOST = "https://api-gateway.coupang.com"
BASE = "/v2/providers/affiliate_open_api/apis/openapi/v1"
ENV_FILE = Path(__file__).resolve().parent.parent / "wooafamily" / ".env.local"
# 쿠팡 파트너스에 맞지 않는 품목
SKIP = re.compile(r"위스키|와인|소주|맥주|막걸리|사케|보드카|담배|전자담배|상품권|기프트|교통카드|복권|수입맥주|하이볼|리큐르|칵테일")


def _load_env():
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                os.environ.setdefault(k.strip(), v.strip())


def _auth(method, path, query=""):
    ak, sk = os.environ["COUPANG_ACCESS_KEY"], os.environ["COUPANG_SECRET_KEY"]
    signed = datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    sig = hmac.new(sk.encode(), (signed + method + path + query).encode(), hashlib.sha256).hexdigest()
    return f"CEA algorithm=HmacSHA256, access-key={ak}, signed-date={signed}, signature={sig}"


def _call(method, path, query=""):
    url = HOST + path + (("?" + query) if query else "")
    req = urllib.request.Request(url, method=method, headers={"Authorization": _auth(method, path, query),
                                                              "Content-Type": "application/json;charset=UTF-8"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))


def final_image(url):
    """광고 차단기에 걸리는 중간 주소는 최종 이미지 주소로 바꾼다."""
    if not url or "ads-partners" not in url:
        return url
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        return urllib.request.urlopen(req, timeout=15).geturl() or url
    except Exception:  # noqa: BLE001
        return url
