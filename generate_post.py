"""
쿠팡 파트너스 상품 글 자동 생성기 (pick.wooahouse.com)

  python generate_post.py "무선 청소기"            # 키워드 1개
  python generate_post.py "가습기" "전기포트"       # 여러 개
  python generate_post.py --batch 5                # keywords.txt 에서 아직 안 쓴 것 5개
  python generate_post.py --batch 5 --push         # 생성 후 GitHub 업로드

키는 이 저장소에 두지 않는다.
  쿠팡   : ../wooafamily/.env.local
  딥시크 : DEEPSEEK_KEY_PATH (블로그 매니저와 같은 파일)
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
POSTS_DIR = BASE_DIR / "_posts"
KEYWORDS = BASE_DIR / "keywords.txt"
DEEPSEEK_KEY_PATH = Path(r"C:\개인\개인 프로젝트\blogwriter_new\blogger_seo_bot\config\deepseek_api_key.txt")

sys.path.insert(0, str(BASE_DIR.parent / "wooafamily" / "collect" / "deal"))
import coupang_links as cl  # noqa: E402  (서명·호출 코드 재사용)
from coupang_phones import final_image  # noqa: E402

PRODUCTS = 5  # 글 하나에 넣는 상품 수


def search_products(keyword):
    query = urllib.parse.urlencode({"keyword": keyword, "limit": 10})
    res = cl._call("GET", cl.BASE + "/products/search", query)
    rows = (res.get("data") or {}).get("productData") or []
    items, seen = [], set()
    for p in rows:
        name = p.get("productName", "").strip()
        if not name or p.get("productId") in seen or not p.get("productUrl"):
            continue
        seen.add(p.get("productId"))
        items.append({
            "name": name,
            "price": int(p.get("productPrice") or 0),
            "image": final_image(p.get("productImage")),
            "url": p["productUrl"],
            "rocket": bool(p.get("isRocket")),
            "free": bool(p.get("isFreeShipping")),
        })
        if len(items) == PRODUCTS:
            break
    return items


def write_article(keyword, items):
    names = "\n".join(f"{i}. {p['name']}" for i, p in enumerate(items, 1))
    prompt = f"""당신은 쇼핑 정보 블로그의 한국어 작가입니다. 키워드 "{keyword}"의 구매 가이드를 씁니다.

아래는 함께 소개할 상품명 목록입니다.
{names}

지켜야 할 것
- 상품을 직접 써 봤거나 구매한 것처럼 쓰지 않습니다. 후기, 평점, 판매량, 순위를 지어내지 않습니다.
- 상품명에 적혀 있지 않은 성능·사양·인증을 단정하지 않습니다. 모르는 것은 "상세 페이지에서 확인하세요"라고 씁니다.
- 가격, 할인율, 배송 조건은 본문에 쓰지 않습니다. (바뀌기 때문에 따로 표시합니다)
- "최고", "1위", "무조건" 같은 과장 표현과 건강·치료 효과 주장을 쓰지 않습니다.
- 링크와 HTML 태그를 넣지 않습니다.

다음 JSON 객체 하나만 출력합니다.
{{
 "title": "키워드를 앞쪽에 둔 30~50자 제목. 이모지 금지",
 "desc": "키워드를 포함한 110~150자 메타 설명",
 "tags": ["연관 검색어 5~7개"],
 "intro": "도입 2~3문장",
 "guide": "마크다운 본문 700~1100자. ## 소제목 2~3개로 고르는 기준과 주의할 점을 설명",
 "picks": ["위 상품 순서대로, 상품명으로 알 수 있는 특징과 어떤 사람에게 맞을지 1~2문장 (정확히 {len(items)}개). 상품명은 다시 쓰지 말 것"],
 "faq": [{{"q": "질문", "a": "답변"}}, {{"q": "질문", "a": "답변"}}, {{"q": "질문", "a": "답변"}}]
}}"""
    key = DEEPSEEK_KEY_PATH.read_text(encoding="utf-8").strip()
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": "deepseek-chat", "messages": [{"role": "user", "content": prompt}],
              "response_format": {"type": "json_object"}, "max_tokens": 3000, "temperature": 0.7},
        timeout=120,
    )
    resp.raise_for_status()
    data = json.loads(resp.json()["choices"][0]["message"]["content"])
    for field in ("title", "desc", "tags", "intro", "guide", "picks", "faq"):
        if not data.get(field):
            raise ValueError(f"딥시크 응답에 {field} 없음")
    if len(data["picks"]) != len(items):
        raise ValueError(f"상품 설명 수가 다름: {len(data['picks'])}/{len(items)}")
    return data


def clean(text):
    """Liquid 문법과 HTML 태그가 섞여 들어오지 않게 한다."""
    return re.sub(r"\{\{|\}\}|\{%|%\}|<[^>]*>", "", str(text)).strip()


def slugify(text):
    text = re.sub(r"[^\w\s가-힣-]", "", text)
    return re.sub(r"\s+", "-", text.strip())[:60].strip("-")


def used_keywords():
    found = set()
    for post in POSTS_DIR.glob("*.md"):
        m = re.search(r'^keyword: (".*")$', post.read_text(encoding="utf-8"), re.M)
        if m:
            found.add(json.loads(m.group(1)))
    return found


def save_post(keyword, items, data):
    now = datetime.datetime.now()
    for item, comment in zip(items, data["picks"]):
        # 설명 앞에 상품명을 되풀이하면 떼어낸다
        item["comment"] = clean(comment).removeprefix(item["name"]).lstrip(" :-")
    front = {
        "layout": "post",
        "title": clean(data["title"]),
        "date": now.strftime("%Y-%m-%d %H:%M:%S +0900"),
        "description": clean(data["desc"]),
        "keyword": keyword,
        "categories": ["추천"],
        "tags": [clean(t) for t in data["tags"]][:7],
        "image": items[0]["image"],
        "price_date": now.strftime("%Y년 %m월 %d일 %H:%M"),
        "products": items,
        "faq": [{"q": clean(f["q"]), "a": clean(f["a"])} for f in data["faq"]],
    }
    # JSON 값은 그대로 YAML 값이므로 따옴표 처리가 필요 없다
    yaml = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in front.items())
    guide = re.sub(r"^# ", "## ", clean(data["guide"]), flags=re.M)
    path = POSTS_DIR / f"{now:%Y-%m-%d}-{slugify(keyword)}.md"
    POSTS_DIR.mkdir(exist_ok=True)
    path.write_text(f"---\n{yaml}\n---\n\n{clean(data['intro'])}\n\n{guide}\n", encoding="utf-8")
    return path


def push(count):
    repo = str(BASE_DIR)
    subprocess.run(["git", "-C", repo, "add", "_posts"], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-m", f"Add {count} posts {datetime.date.today()}"], check=True)
    subprocess.run(["git", "-C", repo, "push"], check=True)


def main():
    parser = argparse.ArgumentParser(description="쿠팡 파트너스 글 생성기")
    parser.add_argument("keywords", nargs="*", help="생성할 키워드")
    parser.add_argument("--batch", type=int, help="keywords.txt 에서 N개")
    parser.add_argument("--push", action="store_true", help="생성 후 GitHub 업로드")
    args = parser.parse_args()

    cl._load_env()
    done = used_keywords()
    todo = list(args.keywords)
    if args.batch:
        listed = [l.strip() for l in KEYWORDS.read_text(encoding="utf-8").splitlines()]
        todo += [k for k in listed if k and not k.startswith("#") and k not in done][:args.batch]
    if not todo:
        parser.error("키워드를 적거나 --batch N 을 지정하세요")

    made = 0
    for n, keyword in enumerate(todo):
        if keyword in done:
            print(f"건너뜀(이미 씀): {keyword}")
            continue
        if n:
            time.sleep(10)  # 쿠팡 검색 API 호출 제한 대비
        try:
            items = search_products(keyword)
            if len(items) < 3:
                print(f"건너뜀(상품 {len(items)}개): {keyword}")
                continue
            path = save_post(keyword, items, write_article(keyword, items))
            done.add(keyword)
            made += 1
            print(f"저장: {path.name}")
        except Exception as e:  # noqa: BLE001
            print(f"실패: {keyword} - {type(e).__name__}: {str(e)[:200]}")

    print(f"생성 {made}/{len(todo)}")
    if args.push and made:
        push(made)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
