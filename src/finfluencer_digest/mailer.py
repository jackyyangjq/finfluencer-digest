"""Send the digest through Gmail, as plain text and HTML in one message."""
from __future__ import annotations

import smtplib
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from .i18n import t
from .render import to_html

ATTEMPTS = 3
RETRY_SECONDS = 30


def send_email(subject: str, md: str, *, sender: str, password: str, to: list[str], sleep=time.sleep) -> None:
    """``password`` is a Gmail app password; the spaces Google displays in it are removed.

    Network and server errors are retried, a rejected password is not.
    """
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, sender, ", ".join(to)
    msg.attach(MIMEText(md, "plain", "utf-8"))
    msg.attach(MIMEText(to_html(md), "html", "utf-8"))
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
                s.login(sender, password.replace(" ", ""))
                s.sendmail(sender, to, msg.as_string())
            return
        except smtplib.SMTPAuthenticationError:
            raise
        except (smtplib.SMTPException, OSError) as e:
            if attempt == ATTEMPTS:
                raise
            print(t("mail.retrying", error=type(e).__name__, seconds=RETRY_SECONDS), flush=True)
            sleep(RETRY_SECONDS)
