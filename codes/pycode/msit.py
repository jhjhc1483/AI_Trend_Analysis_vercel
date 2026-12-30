"""
과학기술정보통신부 보도자료 목록 크롤러.

목록의 제목·링크·날짜가 모두 HTML 안에 들어 있어 브라우저(Selenium) 없이 직접 요청합니다.
 - 사이트가 접속을 가끔 무시합니다(응답 없음). 예전에는 30초 한 번 기다리다 실패해 그날 수집이 0건이 됐으므로,
   짧게 기다리고 여러 번 다시 시도합니다. 한 번 연결되면 그 연결(Session)로 나머지 페이지를 이어서 받습니다.
 - 페이지마다 따로 처리해, 한 페이지를 못 받아도 받은 페이지는 저장합니다.
 - 끝내 못 받은 페이지가 있으면 저장한 뒤 실패로 끝내, 2회차·예비 예약이 다시 수집하도록 합니다.
"""
import re
import sys
import time

import pandas as pd
import requests
from bs4 import BeautifulSoup

from crawler_common import BROWSER_HEADERS, save_results

LIST_URL = "https://www.msit.go.kr/bbs/list.do?sCode=user&mId=307&mPid=208&pageIndex={page}&bbsSeqNo=94"
VIEW_URL = ("https://www.msit.go.kr/bbs/view.do?sCode=user&mId=307&mPid=208&pageIndex=1&bbsSeqNo=94"
            "&nttSeqNo={code}&searchOpt=ALL&searchTxt=")
CATEGORY = "과기정통부 보도자료"
PAGES = (1, 2, 3)

TIMEOUT = (8, 12)    # (연결, 응답) 초. 정상일 때는 1~2초면 받음
RETRY_WAIT = 3       # 실패한 뒤 다음 시도까지 쉬는 시간(초)
TIME_BUDGET = 180    # 전체 시도 시간(초). run_crawlers 의 5분 제한보다 넉넉히 짧게

# 등록일 칸은 비어 있고, 페이지 아래쪽 스크립트가 $('#td_'+'REG_DT'+'_0').html('2026. 12. 28') 처럼 채운다.
# 그 앞에 주석 처리된 같은 모양의 줄이 있고 날짜가 다를 때도 있어, 마지막 값(화면에 보이는 게시일)을 쓴다
DATE_RE = re.compile(r"'REG_DT'\s*\+\s*'_(\d+)'\s*\)\.html\('(20\d{2})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})")


def parse_list(html):
    """목록 HTML에서 [기사명, 분류, 링크, 년, 월, 일] 행을 뽑는다."""
    dates = {}
    for index, y, m, d in DATE_RE.findall(html):
        dates[int(index)] = (y, m.zfill(2), d.zfill(2))

    rows = []
    items = BeautifulSoup(html, "html.parser").select(".board_list .toggle:not(.thead)")
    for index, item in enumerate(items):
        title_el = item.select_one("p.title")
        link_el = item.find("a")
        code = re.search(r"\d+", link_el.get("onclick", "")) if link_el else None
        name = re.sub(r"\s+", " ", title_el.get_text()).strip() if title_el else ""
        if not (name and code and index in dates):
            print(f"항목을 읽지 못해 건너뜀: 제목={name!r}, 링크={bool(code)}, 날짜={index in dates}")
            continue
        rows.append([name, CATEGORY, VIEW_URL.format(code=code.group()), *dates[index]])
    return rows


def fetch_pages(session, pages=PAGES, budget=TIME_BUDGET):
    """
    못 받은 페이지를 돌아가며 다시 시도한다.
    반환: ({페이지: 행 목록}, 끝내 못 받은 페이지 목록)
    """
    results = {}
    pending = list(pages)
    deadline = time.monotonic() + budget
    attempt = 0
    while pending and time.monotonic() < deadline:
        for page in list(pending):
            if time.monotonic() >= deadline:
                break
            attempt += 1
            started = time.monotonic()
            try:
                response = session.get(LIST_URL.format(page=page), timeout=TIMEOUT)
                response.raise_for_status()
                rows = parse_list(response.text)
                if not rows:
                    raise ValueError(f"게시글을 찾지 못함 (페이지 길이 {len(response.text)}자)")
            except (requests.RequestException, ValueError) as e:
                reason = str(e) if isinstance(e, ValueError) else type(e).__name__
                print(f"{page}페이지 받지 못함 (시도 {attempt}, {time.monotonic() - started:.1f}초): {reason}")
                time.sleep(RETRY_WAIT)
                continue
            results[page] = rows
            pending.remove(page)
            print(f"{page}페이지 {len(rows)}건 (시도 {attempt}, {time.monotonic() - started:.1f}초)")
    return results, pending


def main():
    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    results, missing = fetch_pages(session)

    data = [row for page in sorted(results) for row in results[page]]
    print(f"\n총 {len(data)} 건 추출 완료")

    df15 = pd.DataFrame(data, columns=['기사명', '분류', '링크', '년', '월', '일'])
    # 기존 데이터와 합쳐 중복 제거 후 저장 (crawler_common.save_results)
    save_results(df15.to_dict('records'), 'codes/msit.json', "과기정통부")

    if missing:
        print(f"수집 실패: {missing} 페이지를 {TIME_BUDGET}초 동안 받지 못함 (받은 페이지는 저장함)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
