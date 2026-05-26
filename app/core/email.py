import logging
import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from app.core.config import get_settings

logger = logging.getLogger("medassist.email")

settings = get_settings()

SUBJECT = "Tu codigo de verificacion - MedAssist"

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<body style="font-family: Arial, sans-serif; background: #f8fafc; padding: 24px;">
  <div style="max-width: 480px; margin: 0 auto; background: #fff; border-radius: 12px; padding: 32px; box-shadow: 0 2px 8px rgba(0,0,0,0.08);">
    <h2 style="color: #15803d; margin-top: 0;">MedAssist AI</h2>
    <p>Hola,</p>
    <p>Usa el siguiente codigo para verificar tu cuenta:</p>
    <div style="text-align: center; margin: 24px 0;">
      <span style="font-size: 32px; font-weight: bold; letter-spacing: 8px; color: #1f2937; background: #f0fdf4; padding: 12px 24px; border-radius: 8px;">{code}</span>
    </div>
    <p style="color: #6b7280; font-size: 14px;">Este codigo expira en 10 minutos. Si no solicitaste esta verificacion, ignora este mensaje.</p>
  </div>
</body>
</html>
"""

TEXT_TEMPLATE = """
MedAssist AI - Verificacion de cuenta

Tu codigo de verificacion es: {code}

Este codigo expira en 10 minutos.
"""


def send_verification_email(to_email: str, code: str) -> bool:
    """Envia un email con el codigo de verificacion via SMTP (Gmail)."""
    smtp_email = settings.SMTP_EMAIL
    smtp_password = settings.SMTP_PASSWORD

    if not smtp_email or not smtp_password:
        logger.error("SMTP no configurado: SMTP_EMAIL o SMTP_PASSWORD faltan en .env")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = SUBJECT
    msg["From"] = smtp_email
    msg["To"] = to_email

    text_part = MIMEText(TEXT_TEMPLATE.format(code=code), "plain", "utf-8")
    html_part = MIMEText(HTML_TEMPLATE.format(code=code), "html", "utf-8")
    msg.attach(text_part)
    msg.attach(html_part)

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
            server.login(smtp_email, smtp_password)
            server.sendmail(smtp_email, to_email, msg.as_string())
        logger.info("Email de verificacion enviado a %s", to_email)
        return True
    except smtplib.SMTPException as e:
        logger.error("Error SMTP al enviar a %s: %s", to_email, e)
        return False
    except Exception as e:
        logger.error("Error inesperado al enviar email a %s: %s", to_email, e)
        return False


PASSWORD_RESET_SUBJECT = "Codigo para restablecer contrasena - MedAssist"

PASSWORD_RESET_HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<body style="font-family: Arial, sans-serif; background: #f8fafc; padding: 24px;">
  <div style="max-width: 480px; margin: 0 auto; background: #fff; border-radius: 12px; padding: 32px; box-shadow: 0 2px 8px rgba(0,0,0,0.08);">
    <h2 style="color: #15803d; margin-top: 0;">MedAssist AI</h2>
    <p>Hola,</p>
    <p>Recibimos una solicitud para restablecer tu contrasena. Usa el siguiente codigo:</p>
    <div style="text-align: center; margin: 24px 0;">
      <span style="font-size: 32px; font-weight: bold; letter-spacing: 8px; color: #1f2937; background: #f0fdf4; padding: 12px 24px; border-radius: 8px;">{code}</span>
    </div>
    <p style="color: #6b7280; font-size: 14px;">Este codigo expira en 10 minutos. Si no solicitaste este cambio, ignora este mensaje.</p>
  </div>
</body>
</html>
"""

PASSWORD_RESET_TEXT_TEMPLATE = """
MedAssist AI - Restablecer contrasena

Recibimos una solicitud para restablecer tu contrasena.
Tu codigo es: {code}

Este codigo expira en 10 minutos.
Si no solicitaste este cambio, ignora este mensaje.
"""


def send_password_reset_email(to_email: str, code: str) -> bool:
    """Envia un email con el codigo para restablecer contrasena via SMTP."""
    smtp_email = settings.SMTP_EMAIL
    smtp_password = settings.SMTP_PASSWORD

    if not smtp_email or not smtp_password:
        logger.error("SMTP no configurado: SMTP_EMAIL o SMTP_PASSWORD faltan en .env")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = PASSWORD_RESET_SUBJECT
    msg["From"] = smtp_email
    msg["To"] = to_email

    text_part = MIMEText(PASSWORD_RESET_TEXT_TEMPLATE.format(code=code), "plain", "utf-8")
    html_part = MIMEText(PASSWORD_RESET_HTML_TEMPLATE.format(code=code), "html", "utf-8")
    msg.attach(text_part)
    msg.attach(html_part)

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
            server.login(smtp_email, smtp_password)
            server.sendmail(smtp_email, to_email, msg.as_string())
        logger.info("Email de restablecimiento de contrasena enviado a %s", to_email)
        return True
    except smtplib.SMTPException as e:
        logger.error("Error SMTP al enviar a %s: %s", to_email, e)
        return False
    except Exception as e:
        logger.error("Error inesperado al enviar email a %s: %s", to_email, e)
        return False
