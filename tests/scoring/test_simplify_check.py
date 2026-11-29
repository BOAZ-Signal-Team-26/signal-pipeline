"""쉬운 문장 변환 의미 보존 검사. 합성 문장으로 통과·실패 사례를 확인한다."""

from signal_pipeline.scoring.simplify_check import check

ORIG = "이 투자신탁은 원본 손실이 발생할 수 있으며, 판매보수는 연 0.7 % 이고 위험등급은 2등급입니다."


def test_pass():
    ok = "이 펀드는 원금 손실이 날 수 있습니다. 판매보수는 연 0.7%입니다. 위험등급은 2등급입니다."
    assert check(ORIG, ok) == []


def test_new_number_rejected_even_if_same_meaning():
    # 「연」을 「1년에」로 풀어도 새 숫자로 보고 버린다(보수적 판정)
    ok = "원금 손실이 날 수 있습니다. 판매보수는 1년에 0.7%, 위험등급은 2등급입니다."
    assert check(ORIG, ok) == ["숫자 추가: 1년"]


def test_number_changed():
    assert check(
        ORIG, "원금 손실이 날 수 있습니다. 판매보수는 약 1%, 위험등급은 2등급입니다."
    ) == [
        "숫자 누락: 0.7%",
        "숫자 추가: 1%",
    ]


def test_loss_notice_dropped():
    assert check(ORIG, "판매보수는 연 0.7%, 위험등급은 2등급입니다.") == [
        "원금 손실 고지 누락"
    ]


def test_spaced_pdf_text_and_percent_word():
    assert check("총보수 1 . 2 5 %", "총보수는 1.25퍼센트입니다") == []


def test_deposit_protection():
    assert check(
        "예금자보호법에 따라 보호되지 않습니다.",
        "이 상품은 예금처럼 보호받지 못합니다.",
    ) == ["원금 손실 고지 누락"]
