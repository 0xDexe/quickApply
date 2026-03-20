import subprocess
import platform
from playwright.async_api import Page
from core.logger import get_logger

log = get_logger("captcha")

CAPTCHA_INDICATORS = [
    'iframe[src*="recaptcha"]',
    'iframe[src*="hcaptcha"]',
    'iframe[src*="challenge"]',
    '.g-recaptcha',
    '#g-recaptcha',
    '[data-sitekey]',
    '.h-captcha',
    'iframe[title*="reCAPTCHA"]',
    'iframe[title*="hCaptcha"]',
    '#captcha',
    '.captcha',
    '[class*="captcha" i]',
    '[id*="captcha" i]',
    'iframe[src*="turnstile"]',
    'iframe[src*="arkoselabs"]',
    'iframe[src*="funcaptcha"]',
]

VERIFICATION_INDICATORS = [
    'input[name*="otp"]',
    'input[name*="verification_code"]',
    'input[placeholder*="verification code" i]',
    'input[placeholder*="OTP" i]',
    ':text("verify your email")',
    ':text("check your email")',
    ':text("confirmation link")',
    ':text("verify your identity")',
    ':text("two-factor")',
    ':text("2FA")',
    ':text("security check")',
    ':text("verify your phone")',
    ':text("enter the code")',
]

BLOCK_INDICATORS = [
    ':text("unusual activity")',
    ':text("blocked")',
    ':text("too many requests")',
    ':text("rate limit")',
    ':text("temporarily unavailable")',
    ':text("access denied")',
    ':text("please try again later")',
]


def notify(title: str, message: str):
    system = platform.system()
    try:
        if system == "Linux":
            subprocess.Popen(["notify-send", "-u", "critical", title, message],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif system == "Darwin":
            subprocess.Popen([
                "osascript", "-e",
                f'display notification "{message}" with title "{title}" sound name "Funk"'
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif system == "Windows":
            subprocess.Popen([
                "powershell", "-Command",
                f"[System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); "
                f"$n=New-Object System.Windows.Forms.NotifyIcon; "
                f"$n.Icon=[System.Drawing.SystemIcons]::Warning; "
                f"$n.Visible=$true; "
                f'$n.ShowBalloonTip(10000,"{title}","{message}",'
                f"[System.Windows.Forms.ToolTipIcon]::Warning)"
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.warning(f"Desktop notification failed: {e}")
    log.warning(f"ALERT: {title} - {message}")


async def check_page(page: Page) -> dict:
    result = {
        "blocked": False,
        "reason": None,
        "details": ""
    }

    for sel in CAPTCHA_INDICATORS:
        try:
            el = await page.query_selector(sel)
            if el and await el.is_visible():
                result["blocked"] = True
                result["reason"] = "captcha"
                result["details"] = sel
                return result
        except Exception:
            continue

    for sel in VERIFICATION_INDICATORS:
        try:
            el = await page.query_selector(sel)
            if el and await el.is_visible():
                result["blocked"] = True
                result["reason"] = "verification"
                result["details"] = sel
                return result
        except Exception:
            continue

    for sel in BLOCK_INDICATORS:
        try:
            el = await page.query_selector(sel)
            if el and await el.is_visible():
                result["blocked"] = True
                result["reason"] = "rate_limited"
                try:
                    result["details"] = (await el.inner_text())[:200]
                except Exception:
                    result["details"] = sel
                return result
        except Exception:
            continue

    return result


async def try_submit_contact(page: Page, phone: str, email: str) -> bool:
    phone_fields = await page.query_selector_all(
        'input[type="tel"], '
        'input[name*="phone" i], '
        'input[name*="mobile" i], '
        'input[placeholder*="phone" i]'
    )
    for field in phone_fields:
        try:
            if await field.is_visible():
                await field.click()
                await field.fill("")
                await field.type(phone, delay=50)
                log.info(f"Submitted phone for verification: {phone[:6]}***")

                submit = await page.query_selector(
                    'button[type="submit"], button:has-text("Send"), '
                    'button:has-text("Verify"), button:has-text("Continue")'
                )
                if submit:
                    await submit.click()
                return True
        except Exception:
            continue

    email_fields = await page.query_selector_all(
        'input[type="email"], input[name*="email" i]'
    )
    for field in email_fields:
        try:
            if await field.is_visible():
                await field.click()
                await field.fill("")
                await field.type(email, delay=50)
                log.info("Submitted email for verification")

                submit = await page.query_selector(
                    'button[type="submit"], button:has-text("Send"), '
                    'button:has-text("Verify"), button:has-text("Continue")'
                )
                if submit:
                    await submit.click()
                return True
        except Exception:
            continue

    return False
