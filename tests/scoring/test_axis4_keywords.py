"""축 4 키워드 자산(axis4_v2.json) 회귀 테스트. 정규식만 확인하고 DB는 쓰지 않는다."""

import json
import re
import time
from pathlib import Path

import pytest

ASSET = (
    Path(__file__).resolve().parents[2]
    / "src/signal_pipeline/scoring/keywords/axis4_v2.json"
)
ITEMS = json.loads(ASSET.read_text(encoding="utf-8"))["items"]


def _hit(patterns: list[dict], text: str) -> bool:
    return any(re.search(p["re"], text) for p in patterns)


def test_every_regex_compiles():
    for group in ITEMS.values():
        for patterns in group.values():
            for p in patterns:
                re.compile(p["re"])


# 문서 예시: 한 문장이 방법과 측정값을 함께 담으면 3.1·3.2 모두 일치해야 한다
VALUE_SENTENCES = [
    "최근 3년 수익률 변동성이 12.3%로 2등급입니다.",
    "최근 3년  수익률  변동성이\n  12.3 %로   2 등급입니다.",
    "일간 수익률의 최대손실예상액(VaR)이 42.81%임에 따라 6등급 중 2등급에 해당됩니다.",
]


@pytest.mark.parametrize("text", VALUE_SENTENCES)
def test_value_and_grade_matches_3_1_and_3_2(text):
    assert _hit(ITEMS["3.1"]["any"], text)
    assert _hit(ITEMS["3.2"]["any"], text)


ASSET_SENTENCES = [
    "이 투자신탁은 주식에 투자하므로 6등급 중 2등급으로 분류됩니다.",
    "이 투자신탁은 주식에 투자하므로\n6등급  중  2 등급으로\n분류됩니다.",
]


@pytest.mark.parametrize("text", ASSET_SENTENCES)
def test_asset_reason_and_grade_matches_3_2(text):
    assert _hit(ITEMS["3.2"]["any"], text)


def test_table_cell_values_match_3_2():
    assert _hit(ITEMS["3.2"]["any"], "일간 수익률의 VaR 13.66% 3 ")
    assert _hit(ITEMS["3.2"]["any"], "VaR 모형 사용) 91.14% 1등급 (매우 높은 위험)")


# 등급만 말하는 문장과 일반 등급기준표 줄은 3.2에 일치하면 안 된다
NOT_3_2 = [
    "이 투자신탁은 6등급 중 2등급에 해당되는 높은 위험수준의 투자위험을 지니고 있습니다.",
    "이 투자신탁의 위험등급을 2등급으로 분류하였습니다.",
    "이 투자신탁은 2등급(높은 위험)으로 분류됩니다.",
    "연환산 표준편차 25% 초과 1등급",
    "최대손실률이 20%를 초과하는 파생결합증권에 주로 투자하는 집합투자기구 1등급",
    "97.5% VaR 50%초과 50%이하 30%이하 20%이하 10%이하 1%이하",
]


@pytest.mark.parametrize("text", NOT_3_2)
def test_grade_only_or_generic_table_is_not_3_2(text):
    assert not _hit(ITEMS["3.2"]["any"], text)


SCALE = (
    "1등급 매우 높은 위험 2등급 높은 위험 3등급 다소 높은 위험 "
    "4등급 보통 위험 5등급 낮은 위험 6등급 매우 낮은 위험"
)
CAUTION = "이 투자위험 등급은 집합투자업자가 분류한 것으로 판매회사의 분류 등급과는 상이할 수 있습니다."


def test_scale_meaning_and_caution_match():
    assert _hit(ITEMS["3.3"]["meaning"], SCALE)
    assert _hit(ITEMS["3.3"]["meaning"], SCALE.replace(" ", "\n"))
    assert _hit(ITEMS["3.3"]["caution"], CAUTION)


def test_six_grade_division_alone_is_not_meaning():
    text = "투자위험 등급을 6개의 등급으로 나눕니다. 위험등급은 변경될 수 있습니다."
    assert not _hit(ITEMS["3.3"]["meaning"], text)
    assert _hit(ITEMS["3.3"]["caution"], text)


def test_cover_grade_matches_3_4():
    text = "키움투자자산운용(주)는 이 투자신탁의 실제 수익률 변동성을 감안하여 6등급으로 분류하였습니다."
    assert _hit(ITEMS["3.4"]["any"], text)


def test_deposit_protection_matches_11_2():
    text = "이 집합투자증권은 「예금자보호법」에 따라 보호되지 않는 실적배당상품입니다."
    assert _hit(ITEMS["11.2"]["any"], text)
    assert _hit(ITEMS["11.2"]["any"], "예금자\n보호법에 따라 보호되지\n아니하며")


# ---- PR #91 리뷰 반영(키워드 v1) ----


def test_invest_then_grade_statement_matches_3_2():
    assert _hit(ITEMS["3.2"]["any"], "이 펀드는 주식에 투자해 2등급입니다.")


def test_risk_labels_without_grade_context_are_not_3_3_meaning():
    text = (
        "이 투자신탁은 매우 높은 위험을 부담합니다. 일부 자산은 매우 낮은 위험을 가집니다."
        " 위험등급은 변경될 수 있습니다."
    )
    assert not _hit(ITEMS["3.3"]["meaning"], text)


@pytest.mark.parametrize(
    "text",
    [
        "1등급 매우 높은 위험 2등급 높은 위험 3등급 다소 높은 위험 4등급 보통 위험 5등급 낮은 위험 6등급 매우 낮은 위험",
        "위험등급 기준표\n 매우 높은 다소 높은 매우 낮은\n 높은 위험 보통 위험 낮은 위험\n (2등급) (4등급) (5등급)",
        "<투자위험 등급 기준>\n Level 1 매우 높은 위험 ... Level 3 다소 높은 위험 ... Level 4 보통 위험 ... Level 6 매우 낮은 위험",
    ],
)
def test_grade_tables_are_3_3_meaning(text):
    assert _hit(ITEMS["3.3"]["meaning"], text)


def test_distributor_caution_needs_grade_context():
    caution = ITEMS["3.3"]["caution"]
    assert not _hit(caution, "판매회사별 수수료는 상이할 수 있습니다.")
    assert _hit(caution, "판매회사의 분류 등급과는 상이할 수 있습니다.")
    assert _hit(caution, "판매회사가 산정한\n 위험등급과는 상이할 수 있습니다.")


def _pattern(pid: str) -> str:
    return next(p["re"] for p in ITEMS["3.3"]["meaning"] if p["id"] == pid)


SCATTERED_ROWS = (
    "  구  분  수준   개   요\n"
    "      매우\n"
    "  1등급   높은   ① 레버리지 등 수익구조가 특수하여 투자 시 주의가 필요한 집합투자기구\n"
    "      위험\n"
    "      높은   ① 고위험자산에 80% 이상 투자하는 집합투자기구\n"
    "  2등급\n"
    "      위험\n"
    "      다소\n"
    "  3등급   높은   ① 고위험자산에 80% 미만으로 투자하는 집합투자기구\n"
    "  4등급   보통   ① 고위험자산에 50% 미만으로 투자하는 집합투자기구\n"
    "  5등급   낮은   ① 저위험자산에 60% 이상 투자하는 집합투자기구\n"
    "      매우\n"
    "  6등급   ① 단기금융집합투자기구(MMF)\n"
    "      낮은\n"
)
HEADER_ROW = (
    "  등급     1등급      2등급      3등급      4등급      5등급      6등급\n\n"
    "         매우       높은       다소       보통       낮은       매우\n"
    "  수준\n"
    "        높은 위험     위험      높은 위험     위험       위험      낮은 위험\n"
)


@pytest.mark.parametrize("text", [SCATTERED_ROWS, HEADER_ROW])
def test_scattered_grade_table_is_3_3_meaning(text):
    # 표 칸이 줄 단위로 흩어진 등급 기준표(감사 표본 3.3 오판정 19칸의 형태)
    assert re.search(_pattern("scale_grade_rows"), text)
    assert _hit(ITEMS["3.3"]["meaning"], text)


@pytest.mark.parametrize(
    "text",
    [
        # 위험등급 변경 이력표: 등급 숫자가 나오지만 등급 체계의 뜻은 아님
        (
            "변경일 변경전 위험등급 변경후 위험등급\n 2016.07.02 1등급 2등급\n"
            " 2019.03.29 2등급 3등급\n 2021.03.24 3등급 2등급"
        ),
        "6단계의 위험등급 중 위험도가 최고 수준인 1등급으로 분류됩니다. 위험등급은 변경될 수 있습니다.",
        # 신용등급(BBB-등급) 뒤 숫자 나열과 「낮은」 단독: 위험 라벨이 아님
        "BBB-등급 1등급 2등급 3등급 4등급 5등급 6등급 낮은",
        # 라벨 없이 수치 기준만 있는 표는 이 패턴이 잡지 않음(다른 3.3 뜻 패턴의 몫)
        "1등급 50% 초과 2등급 50% 이하 3등급 30% 이하 4등급 20% 이하 5등급 10% 이하 6등급 1% 이하",
    ],
)
def test_grade_numbers_without_scale_labels_are_not_3_3_meaning(text):
    assert not re.search(_pattern("scale_grade_rows"), text)
    assert not re.search(_pattern("scale_grade_header"), text)


ABBREVIATED_ROWS = (
    "  위험등급의 의미\n"
    "  1등급  매우높   ①레버리지 등 수익구조가 특수하여  50% 초과\n"
    "  2등급   높은   ①고위험자산에 80%이상 투자하는  50% 이하\n"
    "  3등급  다소높   ①고위험자산에 80%미만으로 투자하는  30% 이하\n"
    "  4등급  보통위   ①고위험자산에 50%미만으로 투자하는  20% 이하\n"
    "  5등급  낮은위   ①저위험자산에 최소 60%이상 투자하  10% 이하\n"
    "  6등급  매우낮   ①단기금융집합투자기구(MMF)  1% 이하\n"
)
SPLIT_HEADER = (
    "   [위험등급 분류기준_시장위험 등급 기준표(97.5% VaR 모형 사용)]\n"
    "      1등급        3등급            6등급\n"
    "            2등급        4등급   5등급\n"
    "  등급   (매우        (다소              (매우\n"
    "         (높은 위험)      (보통 위험)  (낮은 위험)\n"
    "      높은 위험)    높은 위험)          낮은 위험)\n"
)


def test_abbreviated_labels_are_3_3_meaning():
    assert re.search(_pattern("scale_grade_rows"), ABBREVIATED_ROWS)


def test_split_header_is_3_3_meaning():
    # 머리글이 두 줄로 갈라져 등급 숫자 순서가 1·3·6 / 2·4·5로 나온 표
    assert not re.search(_pattern("scale_grade_rows"), SPLIT_HEADER)
    m = re.search(_pattern("scale_grade_header"), SPLIT_HEADER)
    assert m
    # 근거로 저장되는 일치 구간에 등급 머리글과 라벨이 함께 들어감
    assert "6등급" in m.group() and "낮은" in m.group()


@pytest.mark.parametrize(
    "text",
    [
        "1등급 2등급 3등급 4등급 5등급 " * 300,
        ("1등급 2등급 3등급 4등급 5등급 6등급 " + "가" * 100) * 80,
    ],
)
def test_grade_patterns_finish_fast_without_label(text):
    start = time.perf_counter()
    assert not re.search(_pattern("scale_grade_rows"), text)
    assert not re.search(_pattern("scale_grade_header"), text)
    assert time.perf_counter() - start < 1.0


def test_grade_rows_do_not_backtrack_on_repeated_grades():
    # 「낮은」 라벨 없이 등급 숫자만 반복되는 긴 표(변경 이력 등). 원자 그룹이 없으면 반복 40회에 수 분 걸림
    text = "1등급 2등급 3등급 4등급 5등급 6등급 " * 400
    start = time.perf_counter()
    assert not re.search(_pattern("scale_grade_rows"), text)
    assert not re.search(_pattern("scale_grade_header"), text)
    assert time.perf_counter() - start < 1.0
