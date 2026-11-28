"""PLAN step 14: an email with no file is itself the paper. Done when: an order confirmation, sent directly and
forwarded, lands in the Inbox as a PDF whose text (read by the Hub's own text layer) has the order number, date,
product and price; a second copy is the same bytes (a duplicate). Made-up data, shaped like the CREATE order email:
an empty plain part and the order in HTML."""

from email.message import EmailMessage

import pytest
from sqlmodel import Session

from app.channels.email_parsing import parse_email
from app.channels.email_poller import IGNORED_FOLDER, PROCESSED_FOLDER, poll_once
from app.services.paper_search import pdf_text_of
from tests.test_email_poller import ALLOWED, FakeMailbox, recorder  # noqa: F401  (the poller's own fixtures)

ORDER_HTML = """<html><head><style>p {color: red}</style></head><body>
<p>Olá Ana,</p><p>Obrigado por confiar na LOJA.</p>
<table><tr><td>Número da encomenda::</td><td>ABCDEFXYZ</td></tr>
<tr><td>Data de compra::</td><td>28/11/26</td></tr></table>
<p>Morada de entrega<br>Ana Teste<br>Rua do Exemplo, 1<br>2640-000 Mafra</p>
<table><tr><td>Artigo</td><td>FRITADEIRA DE AR EM VIDRO 6 L - Cor : Off-white</td></tr>
<tr><td>Quantidade</td><td>1</td></tr><tr><td>Montante total do pedido :</td><td>99,95&nbsp;€</td></tr></table>
<p>Até breve 🙂</p>
<p>Esta mensagem foi enviada automaticamente a partir de um e-mail utilizado exclusivamente para o envio de
notificações. As respostas a este e-mail não são verificadas por nenhuma pessoa. Informação básica sobre proteção de
dados: responsável pelo tratamento, a LOJA, S.L.</p></body></html>"""


def _order(sender="encomendas@loja.example", subject="Confirmação da sua encomenda na LOJA: ABCDEFXYZ"):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, "rute@example.com", subject
    msg["Date"], msg["Message-ID"] = "Sat, 28 Nov 2026 14:20:43 +0000", "<order@x>"
    msg.set_content("")                                   # shops send an empty plain part
    msg.add_alternative(ORDER_HTML, subtype="html")
    return msg


def _text_layer(content: bytes, tmp_path) -> str:
    path = tmp_path / "paper.pdf"
    path.write_bytes(content)
    return pdf_text_of(str(path))


def _assert_order(text: str):
    for words in ("ABCDEFXYZ", "Data de compra", "28/11/26", "FRITADEIRA DE AR EM VIDRO 6 L", "99,95 €",
                  "Número da encomenda", "Olá Ana", "Até breve"):
        assert words in text, words


def test_done_when_an_order_email_with_no_file_becomes_a_pdf_with_its_details(tmp_path):
    parsed = parse_email(_order(sender="rute@example.com").as_bytes())
    assert parsed.attachments == [] and parsed.email_paper is not None
    assert parsed.email_paper.filename == "Confirmação da sua encomenda na LOJA ABCDEFXYZ.pdf"
    text = _text_layer(parsed.email_paper.content, tmp_path)
    _assert_order(text)
    assert "Subject: Confirmação da sua encomenda" in text and "color: red" not in text
    again = parse_email(_order(sender="rute@example.com").as_bytes())
    assert again.email_paper.content == parsed.email_paper.content             # same email, same bytes: a duplicate


def test_html_sent_as_the_plain_part_is_read_as_text(tmp_path):
    """The CREATE email: its "plain" part holds the HTML page itself."""
    msg = _order(sender="rute@example.com")
    msg.get_payload()[0].set_content("<!DOCTYPE html PUBLIC>\n" + ORDER_HTML)
    text = _text_layer(parse_email(msg.as_bytes()).email_paper.content, tmp_path)
    _assert_order(text)
    assert "<html" not in text and "DOCTYPE" not in text


def test_a_forwarded_order_keeps_the_shop_header_and_loses_the_fwd(tmp_path):
    original = _order()
    forward = EmailMessage()
    forward["From"], forward["Subject"], forward["Message-ID"] = "rute@example.com", "Fwd: " + original["Subject"], "<f@x>"
    forward.set_content("Para a garantia.")
    forward.add_attachment(original)                      # forwarded as an attachment (message/rfc822)
    parsed = parse_email(forward.as_bytes())
    assert parsed.email_paper.filename == "Confirmação da sua encomenda na LOJA ABCDEFXYZ.pdf"
    text = _text_layer(parsed.email_paper.content, tmp_path)
    _assert_order(text)
    assert "Forwarded message" in text and "From: encomendas@loja.example" in text and "Para a garantia." in text


def test_an_inline_forward_as_gmail_writes_it(tmp_path):
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "rute@example.com", "Fwd: Encomenda ABCDEFXYZ", "<g@x>"
    msg.set_content("---------- Forwarded message ---------\nDe: LOJA <encomendas@loja.example>\n\n")
    msg.add_alternative("<div>---------- Forwarded message ---------<br>De: LOJA</div>" + ORDER_HTML, subtype="html")
    parsed = parse_email(msg.as_bytes())
    assert parsed.email_paper.filename == "Encomenda ABCDEFXYZ.pdf"
    _assert_order(_text_layer(parsed.email_paper.content, tmp_path))


def test_a_long_email_keeps_its_words_and_its_product_pictures_are_part_of_it():
    msg = _order(sender="rute@example.com")
    big = b"\xff\xd8" + b"\x00" * 300_000
    msg.get_payload()[1].add_related(big, maintype="image", subtype="jpeg", cid="<p1>", filename="fritadeira.jpg")
    parsed = parse_email(msg.as_bytes())
    assert parsed.attachments == [] and parsed.email_paper is not None
    assert [s.filename for s in parsed.skipped] == ["fritadeira.jpg"]


def test_a_short_note_with_a_pasted_photo_keeps_the_photo():
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "rute@example.com", "recibo", "<h@x>"
    msg.set_content("Aqui está.")
    msg.add_alternative("<p>Aqui está.</p>", subtype="html")
    msg.get_payload()[1].add_related(b"\xff\xd8" + b"\x00" * 300_000, maintype="image", subtype="jpeg", cid="<r>",
                                     filename="recibo.jpg")
    parsed = parse_email(msg.as_bytes())
    assert [a.filename for a in parsed.attachments] == ["recibo.jpg"] and parsed.email_paper is None


@pytest.mark.asyncio
async def test_the_mailbox_files_the_email_paper_into_the_inbox(engine, recorder):  # noqa: F811
    calls, fake_receive = recorder
    short = EmailMessage()
    short["From"], short["Subject"], short["Message-ID"] = "rute@example.com", "olá", "<s@x>"
    short.set_content("hello")
    mailbox = FakeMailbox({b"1": _order(sender="rute@example.com").as_bytes(), b"2": short.as_bytes()})
    await poll_once(mailbox, lambda: Session(engine), ALLOWED, receive=fake_receive)
    assert mailbox.moves == [(b"1", PROCESSED_FOLDER), (b"2", IGNORED_FOLDER)]
    incoming, kwargs = calls[0]
    assert incoming.filename.endswith("ABCDEFXYZ.pdf") and incoming.content.startswith(b"%PDF-1.4")
    assert incoming.uploaded_by == "rute@example.com" and kwargs["external_ref"] == "email:<order@x>#0"
