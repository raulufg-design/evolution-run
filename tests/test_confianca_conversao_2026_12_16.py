import pathlib
W=pathlib.Path(__file__).resolve().parent.parent
V=(W/"venda.html").read_text(); C=(W/"comparativo.html").read_text(); M=(W/"main.py").read_text()
def test_contador_9(): assert "Pergunta 1 de 8" not in V and "Pergunta 1 de 9" in V
def test_total_parcelado(): assert V.count("R$ 120,36")>=3 and "R$ 120,36" in C
def test_instagram(): assert "instagram.com/raulromao.personal" in V and "instagram.com/raulromao.personal" in C
def test_rodape_legal(): 
    for s in ["Quem vende","Privacidade, cookies","LGPD","Termos resumidos","Goiânia/GO","CREF 12582-G/GO","CNPJ 38.424.267/0001-89","MEI Raul Romão Costa"]: assert s in V
def test_gratuitos(): assert "gratuito" in V.lower() and "gratuito" in C.lower()
def test_miniaturas():
    assert "/miniatura-pdf.jpg" in V and "/miniatura-ebook.jpg" in V and "/exemplo" in V
    assert (W/"miniatura-pdf.jpg.b64").exists() and (W/"miniatura-ebook.jpg.b64").exists()
    assert '"/miniatura-pdf.jpg"' in M
def test_fit_pratico(): assert "Arquivos para Garmin" in V and "calendário do celular" in V and "folha guiada COROS" in V and "passo a passo no e-book" in V
def test_rpe_amostra(): assert "Esforço percebido (PSE)" in V
def test_sem_duplicar():
    assert V.count("Quem vende")==1 and V.count("miniatura-pdf.jpg")==1
