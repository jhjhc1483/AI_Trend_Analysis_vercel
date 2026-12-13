"""
한국정보통신기술협회(TTA) 자료 목록 크롤러.

2026-12 TTA 사이트 개편으로 예전 주소(weeklyDataList)가 열리지 않아 새 목록 주소 2곳으로 교체.
TTA 목록은 브라우저에서 데이터를 불러와 그리는 페이지라 JavaScript 실행이 필요합니다.
 헤드리스 Chrome(Selenium)으로 직접 접속해 그려진 HTML을 읽습니다. (ScraperAPI는 쓰지 않음)
목록 구조가 표(tr)든 카드(li/div)든 읽을 수 있도록, '날짜가 적힌 칸 + 그 안의 링크/제목'을 찾아 파싱합니다.
모든 주소에서 한 건도 못 가져오면 실패로 끝내 run_crawlers 가 알림·재시도하도록 합니다.
"""
import re
import time
import urllib.parse

import pandas as pd
from bs4 import BeautifulSoup

from crawler_common import save_results

# (목록 주소, 제목을 페이지에서 못 찾을 때 쓸 분류 이름)
PAGES = [
    ("https://www.tta.or.kr/tta/publicationHosuList?rep=1&hosuBbsId=1&key=15", "TTA 간행물"),
    ("https://www.tta.or.kr/tta/selectBbsNttList?bbsNo=63&key=441", "TTA 자료실"),
]
DATE_RE = re.compile(r"(20\d{2})[.\-/]\s?(\d{1,2})[.\-/]\s?(\d{1,2})")
ROW_TAGS = ["tr", "li", "article"]
HEADING_SELECTORS = ["[class*='SubGnb_labelContainer__']", "[class*='pageTitle']", "[class*='PageTitle']",
                     "main h2", "main h3", "h2"]


def page_category(soup, fallback):
    for sel in HEADING_SELECTORS:
        el = soup.select_one(sel)
        text = el.get_text(" ", strip=True) if el else ""
        if text and len(text) <= 40:
            return text
    return fallback


def parse_list(html, page_url, fallback_category):
    """렌더링된 HTML에서 (제목, 분류, 링크, 년, 월, 일) 행을 뽑는다."""
    soup = BeautifulSoup(html, "html.parser")
    category = page_category(soup, fallback_category)
    rows, seen = [], set()

    # 날짜 텍스트가 들어 있는 가장 작은 '행' 단위(tr/li/article, 없으면 div)를 찾는다
    for node in soup.find_all(string=DATE_RE):
        m = DATE_RE.search(node)
        row = node.find_parent(ROW_TAGS) or node.find_parent("div")
        if not row:
            continue
        anchors = [a for a in row.find_all("a") if a.get_text(strip=True)]
        if anchors:
            a = max(anchors, key=lambda x: len(x.get_text(strip=True)))
            title = a.get_text(" ", strip=True)
            href = a.get("href", "")
            link = urllib.parse.urljoin(page_url, href) if href and not href.startswith(("javascript", "#")) else ""
        else:
            # 링크가 없는 카드: 날짜를 뺀 가장 긴 텍스트 덩어리를 제목으로
            texts = [t.strip() for t in row.stripped_strings if t.strip() and not DATE_RE.search(t)]
            title = max(texts, key=len) if texts else ""
            link = ""
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 4:
            continue
        if not link:
            link = f"{page_url}&title={urllib.parse.quote(title)}"
        if link in seen:
            continue
        seen.add(link)
        y, mo, d = m.group(1), m.group(2).zfill(2), m.group(3).zfill(2)
        rows.append([title.replace("'", "＇").replace('"', "〃"), category, link, y, mo, d])
    return rows


def fetch_via_selenium(page_url):
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.common.exceptions import TimeoutException
    from webdriver_manager.chrome import ChromeDriverManager

    options = Options()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    # 'eager': 본문(HTML)만 준비되면 진행 — 느린 외부 리소스(광고·통계 스크립트 등) 때문에 막히지 않도록
    options.page_load_strategy = "eager"
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    driver.set_page_load_timeout(30)
    try:
        try:
            driver.get(page_url)
        except TimeoutException:
            # 페이지가 끝까지 안 떠도 지금까지 그려진 내용으로 시도
            print("  페이지 로딩 30초 초과 → 로딩을 멈추고 현재 화면으로 시도")
            try:
                driver.execute_script("window.stop();")
            except Exception:
                pass
        # 목록 데이터는 화면이 뜬 뒤 따로 불러오므로, 목록이 보일 때까지 최대 40초 기다림
        html = driver.page_source
        for _ in range(20):
            time.sleep(2)
            html = driver.page_source
            if parse_list(html, page_url, "TTA"):
                break
        return html
    finally:
        driver.quit()


data = []
for page_url, fallback in PAGES:
    print(f"--- {fallback} 수집 중 ({page_url}) ---")
    rows = []
    try:
        html = fetch_via_selenium(page_url)
        rows = parse_list(html, page_url, fallback)
        print(f"  {len(rows)}건")
        if not rows:
            print(f"  목록을 찾지 못함 (페이지 길이 {len(html)}자, 앞부분: {BeautifulSoup(html, 'html.parser').get_text(' ', strip=True)[:150]})")
    except Exception as e:
        print(f"  접속 실패 ({type(e).__name__}: {str(e)[:120]})")
    for r in rows[:3]:
        print(f"    예: {r[3]}-{r[4]}-{r[5]} [{r[1]}] {r[0][:50]}")
    data.extend(rows)

print(f"\n총 {len(data)} 건 추출 완료")
if not data:
    raise SystemExit("TTA 목록을 하나도 가져오지 못했습니다. (모든 주소에서 실패)")

df17 = pd.DataFrame(data, columns=['제목', '분류', '링크', '년', '월', '일'])

# 기존 데이터와 합쳐 중복 제거 후 저장 (crawler_common.save_results)
full_path = 'codes/tta.json'
save_results(df17.to_dict('records'), full_path, "TTA")
