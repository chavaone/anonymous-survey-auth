from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from .config import SMTPConfig, SurveyConfig


class Mailer:
    def __init__(self, config: SMTPConfig):
        self.config = config

    def send_token(self, recipient: str, survey: SurveyConfig, token: str) -> None:
        username, password = self.config.credentials()

        body = (
            survey.email_body
            .replace("{token}", token)
            .replace("{form_url}", survey.form_url)
            .replace("{survey_title}", survey.title)
        )

        msg = EmailMessage()
        msg["Subject"] = survey.email_subject
        msg["From"] = formataddr((self.config.from_name, self.config.from_email))
        msg["To"] = recipient
        msg.set_content(body)

        context = ssl.create_default_context()

        if self.config.security == "ssl":
            smtp = smtplib.SMTP_SSL(
                self.config.host,
                self.config.port,
                timeout=self.config.timeout_seconds,
                context=context,
            )
        else:
            smtp = smtplib.SMTP(
                self.config.host,
                self.config.port,
                timeout=self.config.timeout_seconds,
            )

        try:
            smtp.ehlo()
            if self.config.security == "starttls":
                smtp.starttls(context=context)
                smtp.ehlo()
            if username and password:
                smtp.login(username, password)
            smtp.send_message(msg)
        finally:
            try:
                smtp.quit()
            except (smtplib.SMTPException, OSError):
                smtp.close()
