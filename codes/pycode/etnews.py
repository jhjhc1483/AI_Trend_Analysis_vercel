from bs4 import BeautifulSoup
import pandas as pd
import os
import re
import time
from requests import Session
from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError, Timeout
from urllib3.util.retry import Retry

from crawler_common import fetch_page, save_results

# 1. 세션 및 재시도 설정
# 연결이 안 될 때 오래 붙잡지 않도록 재시도·대기를 짧게 (예전: 5회 재시도 × 15초 → 페이지당 2분)
session = Session()
retries = Retry(
    total=2,
    backoff_factor=1,
    status_forcelist=[403, 500, 502, 503, 504]
)
session.mount("https://", HTTPAdapter(max_retries=retries))

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

DIRECT_TIMEOUT = (8, 20)   # (연결, 읽기) 초
TIME_BUDGET = 240          # run_crawlers 5분 제한 전에 모은 것까지 저장
HAS_SCRAPER_KEY = bool(os.environ.get("SCRAPER_API_KEY", "").strip())
START = time.time()

# 직접 접속이 연결 단계에서 막힌 호스트 (search.etnews.com 등) → 이후 요청은 ScraperAPI(한국 IP) 경유
blocked_hosts = set()


def get(url):
    """직접 요청하다가 연결이 안 되면(해외 IP 차단·일시 장애) ScraperAPI 한국 IP로 다시 요청."""
    host = url.split("/")[2]
    if host not in blocked_hosts:
        try:
            return session.get(url, headers=headers, timeout=DIRECT_TIMEOUT)
        except (ConnectionError, Timeout) as e:
            if not HAS_SCRAPER_KEY:
                raise
            print(f"  {host} 직접 접속 실패 ({type(e).__name__}) → 이후 ScraperAPI(한국 IP) 경유")
            blocked_hosts.add(host)
    return fetch_page(url, session=session, timeout=60)


data = []

for i in range(1, 6):
    if time.time() - START > TIME_BUDGET:
        print(f"시간 제한({TIME_BUDGET}초)에 가까워 {i}페이지부터는 건너뛰고 지금까지 모은 것을 저장합니다.")
        break
    print(f"--- 현재 {i}페이지 크롤링 중 ---")
    search_url = f"https://search.etnews.com/etnews/search.html?category=CATEGORY1&kwd=%EC%9D%B8%EA%B3%B5%EC%A7%80%EB%8A%A5&pageNum={i}&pageSize=20&reSrchFlag=false&sort=1&startDate=&endDate=&detailSearch=true"
    
    try:
        response = get(search_url)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        
        items = soup.select(".news_list li")
        for item in items:
            if time.time() - START > TIME_BUDGET:
                break
            link = ""
            try:
                title_tag = item.select_one(".text > strong > a")
                if not title_tag: continue              
                name = title_tag.text.strip()

                numbers = re.sub(r'[^\d]', '', title_tag.attrs['href'])
                link = f"https://www.etnews.com/{numbers}"
                
                res_detail = get(link)
                res_detail.raise_for_status()
                soup_detail = BeautifulSoup(res_detail.text, 'html.parser')
                
                time_tag = soup_detail.select_one("time")
                if time_tag:
                    time_text = time_tag.text.replace("발행일 : ", "").strip()
                    parts = time_text.split(' ')
                    date_part = parts[0] # 2025-12-19
                    time_part = parts[1] # 10:30
                    
                    y, m, d = date_part.split('-')
                    hr, mn = time_part.split(':')
                    
                    data.append([name, link, y, m, d, hr, mn])

                time.sleep(0.3)
                
            except Exception as e:
                print(f"상세 페이지 파싱 중 오류 발생 ({link}): {e}")
                continue

    except Exception as e:
        print(f"{i}페이지 목록을 가져오는 중 오류 발생: {e}")

# 2. 데이터프레임 생성 및 정제
df2 = pd.DataFrame(data, columns=['기사명', '링크', '년', '월', '일', '시', '분'])
df2['기사명'] = df2['기사명'].fillna('').str.replace(r'\\', '', regex=True)
df2['기사명'] = df2['기사명'].str.replace('\'', '＇', regex=False).str.replace('\"', '〃', regex=False)

# 기존 데이터와 합쳐 중복 제거 후 저장 (crawler_common.save_results)
full_path = 'codes/etnews.json'
save_results(df2.to_dict('records'), full_path, "etnews")
