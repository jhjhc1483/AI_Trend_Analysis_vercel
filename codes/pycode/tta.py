"""
한국정보통신기술협회(TTA) 'ICT Standard Weekly' 목록 크롤러.

TTA 목록은 NextJS가 브라우저에서 데이터를 불러와 그리는 페이지라 JavaScript 실행이 필요합니다.
 1) 1차: ScraperAPI(한국 IP) JavaScript 렌더링으로 목록이 그려진 HTML을 받아 파싱 (요청당 10크레딧)
    - 2026-12 GitHub Actions(해외 IP)에서 직접 열면 페이지가 끝까지 뜨지 않아 사흘 연속 실패해서 추가
 2) 2차(폴백): ScraperAPI 키가 없거나 1차에서 목록을 못 찾으면 기존처럼 헤드리스 Chrome(Selenium)으로 직접 접속
목록을 하나도 못 가져오면 실패로 끝내 run_crawlers 가 알림·재시도하도록 합니다.
"""
import os
import time
import urllib.parse

import pandas as pd
import requests
from bs4 import BeautifulSoup

from crawler_common import SCRAPER_URL, save_results

URL = "https://www.tta.or.kr/tta/weeklyDataList?rep=1&key=310"
DEFAULT_CATEGORY = "ICT Standard Weekly"   # 메뉴 이름표를 못 찾을 때 쓰는 분류 (지금까지 저장된 값)
ROW_SELECTOR = "tr[class*='Board_row__']"
TITLE_SELECTOR = "td[class*='Board_titleCell__']"
LABEL_SELECTOR = "[class*='SubGnb_labelContainer__']"
DATE_SELECTOR = "td[data-label='등록일']"


def make_row(name, category, link, date_text):
    """제목·등록일(YYYY-MM-DD)·링크로 저장용 행을 만든다. 형식이 맞지 않으면 None."""
    parts = date_text.strip().split("-")
    if not name or len(parts) != 3 or not all(parts):
        return None
    if not link:
        # 링크를 전혀 못 찾으면 제목으로 고유 주소를 만들어 중복 제거에 사용
        link = f"{URL}&title={urllib.parse.quote(name)}"
    return [name, category, link, parts[0], parts[1], parts[2]]


def fetch_via_scraperapi(api_key):
    """ScraperAPI 한국 IP로 JavaScript 렌더링한 HTML을 받아 목록을 파싱."""
    params = {
        "api_key": api_key,
        "url": URL,
        "country_code": "kr",
        "render": "true",
        "wait_for_selector": ROW_SELECTOR,  # 목록 행이 그려질 때까지 기다린 뒤 HTML을 돌려줌
    }
    response = requests.get(SCRAPER_URL, params=params, timeout=120)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    label = soup.select_one(LABEL_SELECTOR)
    category = label.get_text(strip=True) if label and label.get_text(strip=True) else DEFAULT_CATEGORY

    rows = []
    for item in soup.select(ROW_SELECTOR):
        title_el = item.select_one(TITLE_SELECTOR)
        date_el = item.select_one(DATE_SELECTOR)
        if not title_el or not date_el:
            continue
        a = title_el.find("a", href=True) or item.find("a", href=True)
        link = urllib.parse.urljoin(URL, a["href"]) if a else ""
        row = make_row(title_el.get_text(strip=True), category, link, date_el.get_text(strip=True))
        if row:
            rows.append(row)
    return rows


def fetch_via_selenium():
    """헤드리스 Chrome으로 직접 접속 (예전 방식). 목록이 뜰 때까지 최대 20초 기다림."""
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait
    from webdriver_manager.chrome import ChromeDriverManager

    options = Options()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    driver.set_page_load_timeout(40)  # 페이지가 안 뜨면 120초씩 멈춰 있지 않도록

    rows = []
    try:
        driver.get(URL)
        WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.CSS_SELECTOR, ROW_SELECTOR)))
        time.sleep(1)

        labels = driver.find_elements(By.CSS_SELECTOR, LABEL_SELECTOR)
        category = labels[0].text.strip() if labels and labels[0].text.strip() else DEFAULT_CATEGORY

        for item in driver.find_elements(By.CSS_SELECTOR, ROW_SELECTOR):
            try:
                title_el = item.find_element(By.CSS_SELECTOR, TITLE_SELECTOR)
                date_text = item.find_element(By.CSS_SELECTOR, DATE_SELECTOR).text
                links = title_el.find_elements(By.TAG_NAME, "a") or item.find_elements(By.TAG_NAME, "a")
                link = links[0].get_attribute("href") if links else ""
                row = make_row(title_el.text.strip(), category, link, date_text)
                if row:
                    rows.append(row)
            except Exception:
                continue
    finally:
        driver.quit()
    return rows


data = []
api_key = os.environ.get("SCRAPER_API_KEY", "").strip()
if api_key:
    try:
        data = fetch_via_scraperapi(api_key)
        print(f"ScraperAPI(한국 IP) 렌더링으로 {len(data)}건 가져옴")
    except Exception as e:
        print(f"ScraperAPI 렌더링 실패 ({type(e).__name__}: {e})")
else:
    print("경고: ScraperAPI 키가 없어 직접 접속합니다.")

if not data:
    print("헤드리스 Chrome으로 직접 접속을 시도합니다...")
    data = fetch_via_selenium()

print(f"\n총 {len(data)} 건 추출 완료")
if not data:
    raise SystemExit("TTA 목록을 하나도 가져오지 못했습니다. (ScraperAPI·직접 접속 모두 실패)")

df17 = pd.DataFrame(data, columns=['제목', '분류', '링크', '년', '월', '일'])

# 기존 데이터와 합쳐 중복 제거 후 저장 (crawler_common.save_results)
full_path = 'codes/tta.json'
save_results(df17.to_dict('records'), full_path, "TTA")
