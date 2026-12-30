"""msit: 브라우저 없이 받은 목록 HTML 읽기, 응답이 없을 때 재시도, 일부 페이지만 받았을 때 처리 (네트워크 없음)"""
import json

import msit
import pytest
import requests


def list_html(*items):
    """실제 목록과 같은 모양: 날짜 칸은 비어 있고 아래쪽 스크립트가 채움. items = (번호, 제목, 처음 등록일, 게시일)"""
    rows, script = "", ""
    for i, (code, title, registered, shown) in enumerate(items):
        rows += (f'<div class="toggle"><a href="/bbs/view.do?nttSeqNo={code}" onclick="fn_detail({code}); return false;">'
                 f'<p class="title" id="td_NTT_SJ_{i}">{title}</p><div class="date" id="td_REG_DT_{i}"></div></a></div>')
        script += (f"// \t\t$('#td_'+'REG_DT'+'_{i}').html('{registered}');\n"
                   f"//$('#td_'+'REG_DT'+'_{i}').html('{shown}');\n"
                   f"$('#td_'+'REG_DT'+'_{i}').html('{shown.replace('-', '. ')}');\n")
    return (f'<div class="board_list"><div class="toggle thead"><p class="title">제목</p></div>{rows}</div>'
            f"<script>{script}</script>")


class FakeSession:
    """페이지마다 정해 둔 응답을 차례로 돌려준다 (예외면 발생시킴)"""

    def __init__(self, plan):
        self.plan = {page: list(answers) for page, answers in plan.items()}
        self.calls = []
        self.headers = {}

    def get(self, url, timeout):
        page = int(url.split("pageIndex=")[1].split("&")[0])
        self.calls.append(page)
        answers = self.plan[page]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        response = requests.Response()
        response.status_code = 200
        response._content = answer.encode("utf-8")
        response.encoding = "utf-8"
        return response


@pytest.fixture
def clock(monkeypatch):
    """실제로 기다리지 않고 시간만 흐르게 함 (요청 한 번에 10초)"""
    now = [0.0]

    def tick():
        now[0] += 5
        return now[0]

    monkeypatch.setattr(msit.time, "monotonic", tick)
    monkeypatch.setattr(msit.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


def page(n):
    return list_html((3000 + n, f"보도자료 {n}", "2026-12-28", "2026-12-28"))


def test_reads_title_link_and_shown_date():
    rows = msit.parse_list(list_html((3188149, "뇌-컴퓨터  인터페이스 &amp; AI", "2026-12-23", "2026-12-24")))
    assert rows == [["뇌-컴퓨터 인터페이스 & AI", "과기정통부 보도자료",
                     "https://www.msit.go.kr/bbs/view.do?sCode=user&mId=307&mPid=208&pageIndex=1&bbsSeqNo=94"
                     "&nttSeqNo=3188149&searchOpt=ALL&searchTxt=", "2026", "12", "24"]], "주석에 남은 등록일(23일)이 아니라 게시일"


def test_retries_until_the_site_answers(clock):
    timeout = requests.ConnectTimeout("응답 없음")
    session = FakeSession({1: [timeout, timeout, page(1)], 2: [page(2)], 3: [page(3)]})
    results, missing = msit.fetch_pages(session)
    assert sorted(results) == [1, 2, 3] and missing == []
    assert session.calls == [1, 2, 3, 1, 1], "1페이지가 막혀도 2·3페이지를 받고 1페이지로 돌아감"


def test_gives_up_within_the_time_budget(clock):
    session = FakeSession({n: [requests.ReadTimeout("응답 없음")] for n in msit.PAGES})
    results, missing = msit.fetch_pages(session, budget=100)
    assert results == {} and missing == [1, 2, 3]
    assert clock[0] < 150


@pytest.mark.parametrize("first_page, exit_code, saved", [(page(1), 0, 3), (requests.ConnectTimeout("응답 없음"), 1, 2)])
def test_keeps_received_pages_and_reports_missing_ones(clock, monkeypatch, tmp_path, first_page, exit_code, saved):
    """못 받은 페이지가 있으면 받은 것은 저장하되 실패로 끝나야 예비 예약이 다시 수집함"""
    session = FakeSession({1: [first_page], 2: [page(2)], 3: [page(3)]})
    monkeypatch.setattr(msit.requests, "Session", lambda: session)
    (tmp_path / "codes").mkdir()
    monkeypatch.chdir(tmp_path)
    assert msit.main() == exit_code
    assert len(json.loads((tmp_path / "codes" / "msit.json").read_text(encoding="utf-8"))) == saved


def test_page_without_a_list_counts_as_not_received(clock):
    session = FakeSession({1: ["<html>점검 중</html>"], 2: [page(2)], 3: [page(3)]})
    results, missing = msit.fetch_pages(session)
    assert sorted(results) == [2, 3] and missing == [1]
