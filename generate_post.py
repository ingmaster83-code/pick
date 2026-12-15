"""
쿠팡 파트너스 상품 글 자동 생성기 (pick.wooahouse.com)

  python generate_post.py --best 5                 # 쿠팡 베스트 상품 5개, 상품마다 글 1개 (권장)
  python generate_post.py --auto                   # 1개 만들고 바로 업로드 (예약 작업용, 기록은 auto.log)
  python generate_post.py "무선 청소기"            # 키워드 1개 (상품 5개 비교 글)
  python generate_post.py "가습기" "전기포트"       # 여러 개
  python generate_post.py --batch 5                # keywords.txt 에서 아직 안 쓴 것 5개
  python generate_post.py --batch 5 --push         # 생성 후 GitHub 업로드

키는 이 저장소에 두지 않는다.
  GitHub : 저장소 Secrets (.github/workflows/write.yml 이 매시간 실행)
  PC     : 쿠팡 ../wooafamily/.env.local, 딥시크 DEEPSEEK_KEY_PATH
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
POSTS_DIR = BASE_DIR / "_posts"
KEYWORDS = BASE_DIR / "keywords.txt"
DEEPSEEK_KEY_PATH = Path(r"C:\개인\개인 프로젝트\blogwriter_new\blogger_seo_bot\config\deepseek_api_key.txt")

import coupang as cl
from coupang import final_image

SAVE_LOCK = threading.Lock()
PER_PRODUCT = 3  # 같은 상품으로 쓰는 글의 최대 수 (검색어·관점을 바꿔 가며)
ANGLES = ["처음 사는 사람의 고민 해결", "이미 쓰던 것을 바꾸려는 사람", "선물이나 가족용으로 고르는 사람"]
PRODUCTS = 5  # 글 하나에 넣는 상품 수


def search_items(keyword):
    return search_products(keyword, limit=10)


def search_products(keyword, limit=PRODUCTS):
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
            "id": p.get("productId"),
            "name": name,
            "price": int(p.get("productPrice") or 0),
            "image": final_image(p.get("productImage")),
            "url": p["productUrl"],
            "rocket": bool(p.get("isRocket")),
            "free": bool(p.get("isFreeShipping")),
        })
        if len(items) == limit:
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
    return ask_deepseek(prompt, len(items))


def ask_json(prompt, max_tokens=3000, temperature=0.7):
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip() or DEEPSEEK_KEY_PATH.read_text(encoding="utf-8").strip()
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": "deepseek-chat", "messages": [{"role": "user", "content": prompt}],
              "response_format": {"type": "json_object"}, "max_tokens": max_tokens, "temperature": temperature},
        timeout=240,
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def ask_deepseek(prompt, count):
    data = ask_json(prompt)
    for field in ("title", "desc", "tags", "intro", "guide", "picks", "faq"):
        if not data.get(field):
            raise ValueError(f"딥시크 응답에 {field} 없음")
    if len(data["picks"]) != count:
        raise ValueError(f"상품 설명 수가 다름: {len(data['picks'])}/{count}")
    return data


# (쿠팡 카테고리 id, 이름) - 건강식품은 효능 표현 위험이 있어 뺐다
CATS = [(1014, "생활용품"), (1013, "주방용품"), (1016, "가전·디지털"), (1012, "식품"),
        (1029, "반려동물"), (1011, "출산·유아동"), (1010, "뷰티")]


def product_history():
    """{상품ID: [(작성시각, 검색어)]}"""
    found = {}
    for post in POSTS_DIR.glob("*.md"):
        text = post.read_text(encoding="utf-8")
        m = re.search(r"^product_id: (\d+)$", text, re.M)
        if m:
            kw = json.loads(re.search(r'^keyword: (".*")$', text, re.M).group(1))
            when = json.loads(re.search(r'^date: (".*")$', text, re.M).group(1))
            found.setdefault(int(m.group(1)), []).append((when, kw))
    return found


def best_products(count):
    """새 상품을 먼저 고른다. 새 상품이 없으면 글이 적고 오래된 상품을 다시 고른다."""
    history = product_history()
    start = sum(len(v) for v in history.values()) % len(CATS)  # 카테고리를 돌아가며
    order = CATS[start:] + CATS[:start]
    lists, again = [], []
    for cid, name in order:
        try:
            rows = cl._call("GET", cl.BASE + f"/products/bestcategories/{cid}", "limit=30").get("data") or []
        except Exception as e:  # noqa: BLE001
            print(f"베스트 조회 실패: {name} - {str(e)[:100]}")
            continue
        taken = {p["productId"] for rows_ in lists for _, _, p, _ in rows_}
        fresh = []
        for rank, p in enumerate(rows, 1):
            pid = p.get("productId")
            if not pid or pid in taken or cl.SKIP.search(p.get("productName", "")):
                continue
            posts = history.get(int(pid), [])
            if not posts:
                fresh.append((name, rank, p, []))
            elif len(posts) < PER_PRODUCT:
                again.append((len(posts), max(posts)[0], (name, rank, p, [k for _, k in posts])))
        if fresh:
            lists.append(fresh)
        if len(lists) >= count:
            break
        time.sleep(1)
    picked = []
    while any(lists) and len(picked) < count:  # 카테고리를 번갈아 순위 높은 것부터
        picked += [rows_.pop(0) for rows_ in lists if rows_]
    picked = picked[:count]
    again.sort(key=lambda x: x[:2])
    return (picked + [x[2] for x in again])[:count]


def write_single(name, category, rank, used=()):
    prompt = f"""당신은 구매 전환이 잘 되는 상품 소개 글을 쓰는 한국어 카피라이터입니다.
상품명: {name}
분류: {category} (쿠팡 카테고리 베스트 {rank}위)

읽는 사람이 "이거 필요했는데, 가격 한번 볼까" 하고 느끼게 씁니다.
- 이 상품이 해결해 주는 일상의 불편한 장면으로 시작합니다.
- 상품명에서 알 수 있는 특징을 생활 속 이득으로 바꿔 생생하게 설명합니다.
- 어떤 사람에게 잘 맞는지 콕 집어 말하고, 마지막은 가격을 확인해 보라는 권유로 끝냅니다.

지켜야 할 것 (어기면 허위 광고가 됩니다)
- 직접 써 봤거나 산 것처럼 쓰지 않습니다. 후기, 평점, 판매량을 지어내지 않습니다.
- "특가", "할인", "최저가", "한정 수량", "마감 임박", "품절 대란"을 쓰지 않습니다.
- 상품명에 없는 성능·사양·인증·효능을 단정하지 않습니다.
- 가격과 배송 조건은 쓰지 않습니다. (따로 표시합니다)
- 링크와 HTML 태그를 넣지 않습니다.
- 이 지시 사항은 글에 옮겨 적지 않습니다.

다음 JSON 객체 하나만 출력합니다.
{{
 "keyword": "사람들이 이 상품을 찾을 때 검색할 말 (2~4단어)",
 "title": "그 검색어를 앞쪽에 둔, 누르고 싶은 30~50자 제목. 이모지 금지",
 "desc": "검색어를 포함한 110~150자 메타 설명",
 "tags": ["연관 검색어 5~7개"],
 "intro": "공감을 끌어내는 도입 2~3문장",
 "guide": "마크다운 본문 700~1100자. ## 소제목 3개 (이런 분께 필요 / 눈여겨볼 점 / 사기 전 확인할 것)",
 "picks": ["이 상품을 한두 문장으로 추천하는 말 (1개). 상품명은 다시 쓰지 말 것"],
 "faq": [{{"q": "질문", "a": "답변"}}, {{"q": "질문", "a": "답변"}}, {{"q": "질문", "a": "답변"}}]
}}"""
    if used:
        prompt += (f"\n\n이 상품은 다음 검색어로 이미 글을 썼습니다: {', '.join(used)}\n"
                   f"겹치지 않는 새 검색어를 고르고, 이번에는 '{ANGLES[len(used) % len(ANGLES)]}' 관점으로 "
                   "제목·도입·소제목 내용을 새로 씁니다.")
    return ask_deepseek(prompt, 1)


def brand_of(name):
    return re.split(r"[\s,]", name.strip(), 1)[0]


def find_alternatives(query, main_id, main_name, want=2):
    """같은 용도의 다른 상품을 검색해서, 브랜드가 겹치지 않는 것부터 고른다."""
    rows = [r for r in search_items(query) if str(r["id"]) != str(main_id) and r["price"] > 0
            and not cl.SKIP.search(r["name"]) and r["name"][:14] != main_name[:14]]
    chosen, brands = [], {brand_of(main_name)}
    for r in rows:
        if brand_of(r["name"]) not in brands:
            chosen.append(r)
            brands.add(brand_of(r["name"]))
        if len(chosen) == want:
            return chosen
    for r in rows:
        if r not in chosen and len(chosen) < want:
            chosen.append(r)
    return chosen


def plan_post(name, category, used):
    prompt = f"""상품명: {name} (분류: {category})
이 상품을 사려는 사람이 검색창에 입력할 말과, 같은 용도의 다른 상품을 찾기 위한 검색어를 정합니다.
{('이미 쓴 검색어: ' + ', '.join(used) + ' (겹치지 않게 새로 고를 것)') if used else ''}
JSON 객체 하나만 출력합니다.
{{"keyword": "사람들이 찾는 말 2~4단어", "compare_query": "상품군 일반 명칭 1~3단어. 브랜드·모델명·용량은 빼기"}}"""
    return ask_json(prompt, max_tokens=200, temperature=0.3)


def write_rich(keyword, items, category, rank, used=()):
    lines = "\n".join(f"{i}. {p['name']}" + (f"  ← 이 글의 중심 상품 (쿠팡 {category} 베스트 {rank}위)" if i == 1 else "")
                      for i, p in enumerate(items, 1))
    angle = f"\n이번 글은 '{ANGLES[len(used) % len(ANGLES)]}' 관점으로 씁니다." if used else ""
    prompt = f"""당신은 구매 전환이 잘 되는 상품 비교 글을 쓰는 한국어 작가입니다. 검색어는 "{keyword}"입니다.
1번 상품을 중심으로 소개하고, 나머지는 비교용으로 함께 다룹니다.
{lines}{angle}

읽는 사람이 "비교해 보니 내게 맞는 걸 알겠다, 링크 눌러 봐야지" 하고 느끼게 구체적으로 씁니다.

지켜야 할 것 (어기면 허위 광고가 됩니다)
- 직접 써 봤거나 산 것처럼 쓰지 않습니다. 후기, 평점, 판매량을 지어내지 않습니다.
- 장점과 단점은 상품명에 적힌 정보와 그 상품군의 일반적인 특성에서만 끌어냅니다. 수치, 성능, 소재, 인증을 지어내지 않습니다. 확실하지 않은 것은 "상세 페이지에서 확인" 정도로만 언급합니다.
- 브랜드 명성, 인지도, 품질, 사후 대응(AS), 인기, 사용자 만족을 근거로 한 칭찬을 쓰지 않습니다. (확인할 수 없는 내용입니다)
- 단점도 솔직하게 적습니다. 모든 상품이 장점만 있는 것처럼 쓰지 않습니다.
- 상품끼리 가격이 싸다 비싸다를 비교하지 않고 가격 숫자도 쓰지 않습니다.
- "특가", "할인", "최저가", "한정 수량", "마감 임박", "최고", "1위" 같은 표현과 건강·치료 효과 주장을 쓰지 않습니다.
- 링크와 HTML 태그를 넣지 않습니다. 이 지시 사항은 글에 옮겨 적지 않습니다.

JSON 객체 하나만 출력합니다.
{{
 "title": "검색어를 앞쪽에 둔 누르고 싶은 30~55자 제목. 비교·선택 기준이 드러나게. 이모지 금지",
 "desc": "검색어 포함 110~150자 메타 설명",
 "tags": ["연관 검색어 6~8개"],
 "intro": "공감 가는 일상 장면으로 시작하는 도입 3~4문장",
 "guide": "1번 상품 중심의 마크다운 본문 1900~2700자. ## 소제목 4개: 이런 분께 필요합니다 / 눈여겨볼 점 / 이렇게 쓰면 더 좋습니다 / 사기 전 확인할 것. 소제목 아래는 단락 3개 안팎. 상품군을 고를 때의 일반적인 기준, 쓰는 상황별 예시, 관리·보관 요령까지 구체적으로",
 "compare_intro": "어떤 기준(용도, 구성, 관리 편의 등)으로 비교했는지 2~3문장",
 "items": [{{"comment": "상품 소개 1~2문장 (상품명 반복 금지)", "pros": ["장점 2~3개, 각 25자 안팎"], "cons": ["단점이나 확인할 점 1~2개"], "for": "어떤 분께 맞는지 한 문장"}} x {len(items)}개, 위 번호 순서],
 "verdict": "상황별 추천 정리 3~4문장. '~라면 1번, ~라면 2번'처럼 번호와 브랜드로 구분",
 "faq": [{{"q": "비교·구매와 관련된 구체적 질문", "a": "답변 2~3문장"}} x 5개]
}}"""
    data = ask_json(prompt, max_tokens=6000)
    for field in ("title", "desc", "tags", "intro", "guide", "compare_intro", "items", "verdict", "faq"):
        if not data.get(field):
            raise ValueError(f"딥시크 응답에 {field} 없음")
    if len(data["items"]) != len(items) or any(not d.get("pros") or not d.get("cons") for d in data["items"]):
        raise ValueError("상품별 장단점이 부족함")
    if len(data["guide"]) < 1300:
        raise ValueError(f"본문이 짧음: {len(data['guide'])}자")
    return data


def build_rich(main_item, main_id, category, rank, used=()):
    """중심 상품 + 비교 상품 2개로 긴 글 데이터를 만든다. 비교 상품을 못 찾으면 None."""
    plan = plan_post(main_item["name"], category, used)
    keyword = clean(plan.get("keyword") or main_item["name"][:30])
    if keyword in used:
        raise ValueError(f"이미 쓴 검색어를 다시 골랐음: {keyword}")
    time.sleep(1)
    alts = find_alternatives(clean(plan.get("compare_query") or keyword), main_id, main_item["name"])
    if not alts:
        return keyword, None, None
    items = [main_item] + [{k: v for k, v in a.items() if k != "id"} for a in alts]
    return keyword, items, write_rich(keyword, items, category, rank, used)


def make_single(category, rank, p, used=()):
    item = {
        "name": p["productName"].strip(),
        "price": int(p.get("productPrice") or 0),
        "image": final_image(p.get("productImage")),
        "url": p["productUrl"],
        "rocket": bool(p.get("isRocket")),
        "free": bool(p.get("isFreeShipping")),
    }
    badge = f"쿠팡 {category} 베스트 {rank}위"
    pid = int(p["productId"])
    keyword, items, data = build_rich(item, pid, category, rank, used)
    if data is None:  # 비교할 상품을 못 찾으면 예전 방식(1개 소개)
        data = write_single(item["name"], category, rank, used)
        keyword = clean(data.get("keyword") or keyword)
        return save_post(keyword, [item], data, category=category,
                         extra={"single": True, "badge": badge, "product_id": pid})
    return save_post(keyword, items, data, category=category,
                     extra={"single": True, "compare": True, "badge": badge, "product_id": pid})


# 딥시크가 지시문을 글에 옮겨 적은 문장
LEAK = re.compile(r"[^.?!\n\"]*상품명에 없는[^.?!\n\"]*[.?!][ \t]*")


def clean(text):
    """Liquid 문법과 HTML 태그가 섞여 들어오지 않게 한다."""
    text = re.sub(r"\{\{|\}\}|\{%|%\}|<[^>]*>", "", str(text))
    return LEAK.sub("", text).strip()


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


def save_post(keyword, items, data, category="추천", extra=None, path=None, date=None):
    now = datetime.datetime.now()
    if data.get("items"):
        for item, d in zip(items, data["items"]):
            item["comment"] = clean(d.get("comment", "")).removeprefix(item["name"]).lstrip(" :-")
            item["pros"] = [clean(x) for x in d["pros"]][:4]
            item["cons"] = [clean(x) for x in d["cons"]][:3]
            item["for"] = clean(d.get("for", ""))
        extra = {**(extra or {}), "compare_intro": clean(data["compare_intro"]), "verdict": clean(data["verdict"])}
    else:
        for item, comment in zip(items, data["picks"]):
            # 설명 앞에 상품명을 되풀이하면 떼어낸다
            item["comment"] = clean(comment).removeprefix(item["name"]).lstrip(" :-")
    front = {
        "layout": "post",
        "title": clean(data["title"]),
        "date": date or now.strftime("%Y-%m-%d %H:%M:%S +0900"),
        "description": clean(data["desc"]),
        "keyword": keyword,
        "categories": [category],
        "tags": [clean(t) for t in data["tags"]][:7],
        "image": items[0]["image"],
        "price_date": now.strftime("%Y년 %m월 %d일 %H:%M"),
        "products": items,
        "faq": [{"q": clean(f["q"]), "a": clean(f["a"])} for f in data["faq"]][:5],
    }
    if date:
        front["last_modified_at"] = now.strftime("%Y-%m-%d %H:%M:%S +0900")
    front.update(extra or {})
    # JSON 값은 그대로 YAML 값이므로 따옴표 처리가 필요 없다
    yaml = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in front.items())
    guide = re.sub(r"^# ", "## ", clean(data["guide"]), flags=re.M)
    overwrite = path is not None
    path = path or POSTS_DIR / f"{now:%Y-%m-%d}-{slugify(keyword)}.md"
    n = 2
    with SAVE_LOCK:
        while path.exists() and not overwrite:
            path = POSTS_DIR / f"{now:%Y-%m-%d}-{slugify(keyword)}-{n}.md"
            n += 1
        POSTS_DIR.mkdir(exist_ok=True)
        path.write_text(f"---\n{yaml}\n---\n\n{clean(data['intro'])}\n\n{guide}\n", encoding="utf-8")
    return path


def git(*args):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 예약 실행 때 창이 뜨지 않게
    r = subprocess.run(["git", "-C", str(BASE_DIR), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=flags, timeout=180)
    if r.returncode:
        raise RuntimeError(f"git {args[0]} 실패: {r.stderr.strip()[-300:]}")


def push(count):
    git("add", "_posts")
    git("commit", "-m", f"Add {count} posts {datetime.date.today()}")
    git("pull", "--rebase", "--autostash")
    git("push")


def main():
    parser = argparse.ArgumentParser(description="쿠팡 파트너스 글 생성기")
    parser.add_argument("keywords", nargs="*", help="생성할 키워드")
    parser.add_argument("--batch", type=int, help="keywords.txt 에서 N개")
    parser.add_argument("--push", action="store_true", help="생성 후 GitHub 업로드")
    parser.add_argument("--best", type=int, help="쿠팡 베스트 상품 N개를 상품별 글로")
    parser.add_argument("--auto", action="store_true", help="1개 생성 후 업로드 (예약 작업용)")
    args = parser.parse_args()
    if args.auto:
        args.best, args.push = 1, True
        sys.stdout = sys.stderr = open(BASE_DIR / "auto.log", "a", encoding="utf-8", buffering=1)
        print(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M}")

    cl._load_env()
    done = used_keywords()
    todo = list(args.keywords)
    if args.batch:
        listed = [l.strip() for l in KEYWORDS.read_text(encoding="utf-8").splitlines()]
        todo += [k for k in listed if k and not k.startswith("#") and k not in done][:args.batch]
    if not todo and not args.best:
        parser.error("--best N, --batch N 또는 키워드를 지정하세요")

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

    picked = best_products(args.best) if args.best else []
    def one(job):
        category, rank, p, used = job
        try:
            print(f"저장: {make_single(category, rank, p, used).name}")
            return 1
        except Exception as e:  # noqa: BLE001
            print(f"실패: {p.get('productName', '')[:40]} - {type(e).__name__}: {str(e)[:200]}")
            return 0

    with ThreadPoolExecutor(max_workers=5) as pool:  # 딥시크 호출을 동시에
        made += sum(pool.map(one, picked))

    print(f"생성 {made}/{len(todo) + len(picked)}")
    if args.push and made:
        push(made)
    if not made:
        sys.exit(1)  # 하나도 못 만들면 실패로 표시


if __name__ == "__main__":
    if sys.stdout:  # pythonw 로 실행하면 None
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"중단: {type(e).__name__}: {str(e)[:300]}")
        sys.exit(1)
