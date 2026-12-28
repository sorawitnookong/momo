from momo.tray import Tray, label


def test_label_says_what_is_going_on():
    assert label(0, False) == "Momo ทำงานอยู่ ไม่มีเซิร์ฟเปิด"
    assert "2 ตัว" in label(2, False)
    assert "กำลังเซฟ" in label(2, True)
    assert all(len(label(n, c)) < 128 for n in (0, 99) for c in (True, False))  # Windows cuts it there


def test_closing_asks_only_when_a_server_is_on():
    asked, closed = [], []

    def tray(count, answer):
        return Tray("http://x/", lambda: count, lambda: False, lambda: closed.append(count), lambda text: asked.append(text) or answer)
    tray(0, False).quit()
    assert closed == [0] and not asked
    tray(2, False).quit()
    assert closed == [0] and "2 ตัว" in asked[0]
    tray(2, True).quit()
    assert closed == [0, 2]
