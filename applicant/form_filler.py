import asyncio
import random
from pathlib import Path
from playwright.async_api import Page, ElementHandle, BrowserContext
from core.config import get_config
from core.logger import get_logger
from core import database as db
from applicant import field_resolver
from applicant.account_creator import AccountCreator
from applicant import captcha

log = get_logger("form_filler")


class FormFiller:
    def __init__(self):
        self.config = get_config()
        self.user = self.config["user"]
        self.resume_path = Path(self.user["resume_path"]).resolve()
        self.account_creator = AccountCreator()
        self.fields_filled = 0
        self.resume_uploaded = False

    async def _check_captcha(self, page: Page, company: str, title: str) -> str:
        check = await captcha.check_page(page)
        if not check["blocked"]:
            return "clear"

        reason = check["reason"]

        if reason == "verification":
            phone = self.user.get("phone", "")
            email = self.user.get("email", "")
            submitted = await captcha.try_submit_contact(page, phone, email)
            if submitted:
                captcha.notify(
                    "QuickApply: Verification needed",
                    f"[{company}] {title} - contact info submitted, check your phone/email"
                )
                return "verification_pending"

        captcha.notify(
            f"QuickApply: {reason.upper()}",
            f"[{company}] {title} - manual action required. Retrigger with: "
            f"python main.py --retrigger"
        )
        return reason

    async def apply_linkedin_easy(self, page: Page, job_id: int,
                                   company: str = "", title: str = "") -> dict:
        self.fields_filled = 0
        self.resume_uploaded = False

        try:
            status = await self._check_captcha(page, company, title)
            if status not in ("clear", "verification_pending"):
                self._record(job_id, "linkedin_easy_apply", "captcha_blocked", status)
                return {"status": "captcha_blocked", "error": status}

            apply_btn = await page.query_selector(
                'button.jobs-apply-button, '
                'button[data-control-name="jobdetails_topcard_inapply"], '
                'button:has-text("Easy Apply")'
            )
            if not apply_btn:
                return {"status": "error", "error": "no easy apply button"}

            await apply_btn.click()
            await page.wait_for_timeout(2000)

            for step in range(10):
                status = await self._check_captcha(page, company, title)
                if status not in ("clear", "verification_pending"):
                    self._record(job_id, "linkedin_easy_apply", "captcha_blocked", status)
                    return {"status": "captcha_blocked", "error": status}

                modal = await page.query_selector(
                    '.jobs-easy-apply-content, '
                    '.jobs-easy-apply-modal, '
                    '[class*="easy-apply"]'
                )
                if not modal:
                    break

                inputs = await self._collect_fields(page)
                for fi in inputs:
                    await self._fill_field(page, fi)
                    await asyncio.sleep(random.uniform(0.2, 0.6))

                file_inputs = await page.query_selector_all('input[type="file"]')
                for fi in file_inputs:
                    await self._upload_resume(fi)

                submit_btn = await page.query_selector(
                    'button[aria-label*="Submit"], '
                    'button:has-text("Submit application"), '
                    'button:has-text("Submit")'
                )
                if submit_btn:
                    await submit_btn.click()
                    await page.wait_for_timeout(2000)
                    log.info(f"Submitted LinkedIn Easy Apply for job {job_id}")
                    break

                next_btn = await page.query_selector(
                    'button[aria-label*="Continue"], '
                    'button[aria-label*="Next"], '
                    'button:has-text("Next"), '
                    'button:has-text("Continue"), '
                    'button:has-text("Review")'
                )
                if next_btn:
                    await next_btn.click()
                    await page.wait_for_timeout(1500)
                else:
                    break

            self._record(job_id, "linkedin_easy_apply", "filled")
            return {
                "status": "filled",
                "method": "linkedin_easy_apply",
                "fields_filled": self.fields_filled,
                "resume_uploaded": self.resume_uploaded
            }

        except Exception as e:
            log.error(f"LinkedIn Easy Apply failed for job {job_id}: {e}")
            self._record(job_id, "linkedin_easy_apply", "error", str(e))
            return {"status": "error", "error": str(e)}

    async def apply_company_site(self, context: BrowserContext, job_id: int,
                                  company_url: str, company: str = "", title: str = "") -> dict:
        self.fields_filled = 0
        self.resume_uploaded = False

        page = await context.new_page()
        try:
            account = await self.account_creator.ensure_account(page, company_url)
            if account and account.get("login_url"):
                log.info(f"Account ready for {company_url}")

            await page.goto(company_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)

            status = await self._check_captcha(page, company, title)
            if status not in ("clear", "verification_pending"):
                self._record(job_id, "company_site", "captcha_blocked", status)
                return {"status": "captcha_blocked", "error": status}

            apply_btn = await self._find_apply_button(page)
            if apply_btn:
                await apply_btn.click()
                await page.wait_for_timeout(2000)

                status = await self._check_captcha(page, company, title)
                if status not in ("clear", "verification_pending"):
                    self._record(job_id, "company_site", "captcha_blocked", status)
                    return {"status": "captcha_blocked", "error": status}

            for step in range(15):
                status = await self._check_captcha(page, company, title)
                if status not in ("clear", "verification_pending"):
                    self._record(job_id, "company_site", "captcha_blocked", status)
                    return {"status": "captcha_blocked", "error": status}

                inputs = await self._collect_fields(page)
                if not inputs:
                    break

                for fi in inputs:
                    await self._fill_field(page, fi)
                    await asyncio.sleep(random.uniform(0.3, 0.8))

                file_inputs = await page.query_selector_all('input[type="file"]')
                for fi in file_inputs:
                    await self._upload_resume(fi)

                submit_btn = await page.query_selector(
                    'button[type="submit"]:has-text("Submit"), '
                    'button:has-text("Submit application"), '
                    'input[type="submit"]'
                )
                if submit_btn:
                    await submit_btn.click()
                    await page.wait_for_timeout(3000)
                    log.info(f"Submitted company site application for job {job_id}")
                    break

                next_btn = await page.query_selector(
                    'button:has-text("Next"), '
                    'button:has-text("Continue"), '
                    'button:has-text("Save and continue"), '
                    'a:has-text("Next")'
                )
                if next_btn:
                    await next_btn.click()
                    await page.wait_for_timeout(2000)
                else:
                    break

            self._record(job_id, "company_site", "filled")
            return {
                "status": "filled",
                "method": "company_site",
                "fields_filled": self.fields_filled,
                "resume_uploaded": self.resume_uploaded
            }

        except Exception as e:
            log.error(f"Company site apply failed for job {job_id}: {e}")
            self._record(job_id, "company_site", "error", str(e))
            return {"status": "error", "error": str(e)}

        finally:
            await page.close()

    async def _find_apply_button(self, page: Page) -> ElementHandle | None:
        selectors = [
            'a:has-text("Apply")', 'button:has-text("Apply")',
            'a:has-text("Apply now")', 'button:has-text("Apply now")',
            'a:has-text("Apply for this job")', 'button:has-text("Apply for this job")',
            'a[href*="apply"]', 'a[class*="apply"]', 'button[class*="apply"]',
            '#apply-button', '.apply-btn', '.apply-button',
        ]
        for sel in selectors:
            btn = await page.query_selector(sel)
            if btn:
                return btn
        return None

    async def _collect_fields(self, page: Page) -> list[dict]:
        fields = []
        inputs = await page.query_selector_all(
            "input:not([type='hidden']):not([type='submit']):not([type='button']), "
            "select, textarea"
        )

        for el in inputs:
            try:
                if not await el.is_visible():
                    continue
            except Exception:
                continue

            field_type = await el.get_attribute("type") or await el.evaluate("e => e.tagName.toLowerCase()")
            name = await el.get_attribute("name") or await el.get_attribute("id") or ""
            placeholder = await el.get_attribute("placeholder") or ""
            aria_label = await el.get_attribute("aria-label") or ""

            is_mandatory = await self._check_mandatory(el, page)

            label_text = ""
            try:
                label_el = await el.evaluate_handle(
                    """e => {
                        if (e.id) {
                            let l = document.querySelector('label[for="' + e.id + '"]');
                            if (l) return l;
                        }
                        return e.closest('label') || e.closest('.field, .form-group, .form-field')?.querySelector('label, .label, legend');
                    }"""
                )
                if label_el:
                    label_text = await label_el.inner_text()
            except Exception:
                pass

            label = label_text or aria_label or placeholder

            options = []
            if field_type == "select":
                option_els = await el.query_selector_all("option")
                for opt in option_els:
                    opt_text = (await opt.inner_text()).strip()
                    if opt_text and opt_text.lower() not in ("select", "choose", "--", ""):
                        options.append(opt_text)

            fields.append({
                "element": el,
                "type": field_type,
                "name": name,
                "label": label,
                "options": options,
                "mandatory": is_mandatory
            })

        return fields

    async def _check_mandatory(self, el: ElementHandle, page: Page) -> bool:
        try:
            required = await el.get_attribute("required")
            if required is not None:
                return True

            aria_req = await el.get_attribute("aria-required")
            if aria_req == "true":
                return True

            has_star = await el.evaluate("""e => {
                if (e.id) {
                    let label = document.querySelector('label[for="' + e.id + '"]');
                    if (label && label.textContent.includes('*')) return true;
                }
                let parent = e.closest('.field, .form-group, .form-field, label');
                if (parent) {
                    let label = parent.querySelector('label, .label, legend');
                    if (label && label.textContent.includes('*')) return true;
                    let req = parent.querySelector('.required, .required-indicator, abbr[title="required"]');
                    if (req) return true;
                }
                return false;
            }""")
            return bool(has_star)
        except Exception:
            return False

    async def _fill_field(self, page: Page, field_info: dict):
        el = field_info["element"]
        ftype = field_info["type"]
        label = field_info["label"]
        name = field_info["name"]
        options = field_info["options"]
        mandatory = field_info["mandatory"]

        if ftype == "file":
            return

        resolution = field_resolver.resolve(label, name, ftype, options, is_mandatory=mandatory)
        mapped_key = resolution["mapped_key"]
        value = resolution.get("value", "")

        if mapped_key in ("__skip__", "__unknown__") or not value:
            if mandatory and not value:
                log.warning(f"MANDATORY field has no answer: {label or name} (mapped={mapped_key})")
            else:
                log.info(f"Skipping: {label or name} (mapped={mapped_key})")
            return

        try:
            if ftype == "select":
                await self._fill_select(el, value, options)
            elif ftype in ("checkbox", "radio"):
                await self._fill_checkbox_radio(el, value)
            else:
                await el.click()
                await el.fill("")
                await el.type(value, delay=random.randint(30, 80))

            self.fields_filled += 1
            tag = "[MANDATORY] " if mandatory else ""
            log.info(f"Filled: {tag}{label or name} = {value[:60]}")
        except Exception as e:
            log.warning(f"Could not fill {label or name}: {e}")

    async def _fill_select(self, el: ElementHandle, value: str, options: list[str]):
        value_lower = value.lower()
        for opt in options:
            if value_lower in opt.lower() or opt.lower() in value_lower:
                await el.select_option(label=opt)
                return
        if "yes" in value_lower:
            for opt in options:
                if "yes" in opt.lower():
                    await el.select_option(label=opt)
                    return
        if "no" in value_lower:
            for opt in options:
                if "no" in opt.lower():
                    await el.select_option(label=opt)
                    return
        if options:
            await el.select_option(index=1)

    async def _fill_checkbox_radio(self, el: ElementHandle, value: str):
        is_checked = await el.is_checked()
        should_check = value.lower() in ("true", "yes", "1")
        if should_check and not is_checked:
            await el.check()
        elif not should_check and is_checked:
            await el.uncheck()

    async def _upload_resume(self, file_input: ElementHandle):
        if not self.resume_path.exists():
            log.error(f"Resume not found: {self.resume_path}")
            return

        try:
            await file_input.set_input_files(str(self.resume_path))
            self.resume_uploaded = True
            log.info(f"Uploaded resume: {self.resume_path.name}")
        except Exception as e:
            log.error(f"Resume upload failed: {e}")

    def _record(self, job_id: int, method: str, status: str, error: str = None):
        db.execute(
            """INSERT INTO applications (job_id, apply_method, status, fields_filled, resume_uploaded, error_message)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (job_id, method, status, self.fields_filled, int(self.resume_uploaded), error)
        )
