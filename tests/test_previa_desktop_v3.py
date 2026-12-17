from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def test_v3_padrao_admin_escala_proporcional():
    for nome in ("venda.html","index.html"):
        html=(ROOT/nome).read_text(encoding="utf-8")
        assert "@media(min-width:1024px)" in html
        assert "body .max-w-6xl{max-width:none;width:100%" in html, nome
        assert "padding-left:clamp(16px,3vw,56px)" in html, nome
        assert "html{font-size:clamp(16px,1.18vw,26px)}" in html, nome
    main=(ROOT/"main.py").read_text(encoding="utf-8")
    assert "clamp(248px,15vw,340px)" in main
