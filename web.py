import json
import os
import re
import subprocess
import socket
import time
from playwright.sync_api import sync_playwright

MAX_STEPS = 25
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(BASE_DIR, "chrome_profile")
CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
DEBUG_PORT = 9988

_session = {
    "pw": None,
    "browser": None,
    "context": None,
    "page": None,
    "chrome_proc": None,
}

_WEB_AGENT_PROMPT = """\
You are a browser automation agent. You receive interactive elements and visible text from the current page. Pick the SINGLE next action.

OUTPUT RAW JSON ONLY. No text. No markdown.

Actions:
{"action":"navigate","url":"https://..."}
{"action":"new_tab","url":"https://..."}
{"action":"click","id":5}
{"action":"type","id":5,"text":"hello"}
{"action":"focus_and_type","selector":"#id","text":"hello"}
{"action":"press","key":"Enter"}
{"action":"scroll","direction":"down"}
{"action":"wait","seconds":10}
{"action":"back"}
{"action":"done","summary":"result"}

RULES:
- Go DIRECTLY to target site. NEVER google a site.
- For YouTube search: {"action": "navigate", "url": "https://www.youtube.com/results?search_query=your+query"}.
- "id" = number from element list [5].
- Complete the ENTIRE task before "done". Multi-part tasks need ALL parts done.
- Only scroll if needed element is NOT in current list.
- After search/navigation, wait for page to settle before acting.
- On search results: click the FIRST video/link result. Ignore sidebar, ads, navigation.

MEDIA RULE:
- The INSTANT you click a video/song to play it, if there are MORE parts to the task, move to the next part immediately (e.g. new_tab). If the video was the LAST part, do {"action": "done", "summary": "Playing..."}.
- Do NOT try to control video players. Do NOT wait after clicking play.

TABS — CRITICAL:
- For MULTI-SITE tasks (e.g. "play song on YouTube AND open notes"), use {"action":"new_tab","url":"..."} for EVERY site AFTER the first.
- NEVER use "navigate" to go to a different site when something is already playing/running — that kills the previous tab.
- After opening a new tab, the agent automatically switches to that tab.

WRITING/NOTES:
- If the user says "open notes" or "write something", use https://keep.google.com (Google Keep) or https://anotepad.com as the notes site.
- To write on anotepad.com: click the text area, then type the content.

COMMENTING (YouTube):
- scroll once → click "Add a comment..." → type → click "Comment" button.
- If input doesn't work, use focus_and_type with selector "#contenteditable-root".

OTHER:
- NEVER repeat failed actions.
- After a wait action, READ the "Text:" section for results (speed test, scores, etc.).
- CONDITIONAL TASKS: check page text before deciding.
- If a result isn't visible, use {"action": "wait", "seconds": 10} until it appears.

COMPLETION — CRITICAL:
- You will see "COMPLETED SO FAR:" showing what you already did. NEVER redo completed actions.
- Once ALL parts of the task are done, IMMEDIATELY return {"action": "done", "summary": "brief description"}.
- If you already played a video AND wrote content, you are DONE. Stop.
- JSON only.\n/no_think"""


def _is_port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _launch_chrome():
    os.makedirs(PROFILE_DIR, exist_ok=True)
    if _is_port_open(DEBUG_PORT):
        return None
    proc = subprocess.Popen(
        [
            CHROME_PATH,
            f"--remote-debugging-port={DEBUG_PORT}",
            f"--user-data-dir={PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-default-apps",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if _is_port_open(DEBUG_PORT):
            return proc
        time.sleep(0.5)
    raise RuntimeError("Chrome failed to start")


def _ensure_browser():
    """Connect to Chrome, reusing existing session if alive."""
    s = _session
    if s["page"] and s["browser"]:
        try:
            _ = s["page"].url
            return s["page"], s["context"]
        except Exception:
            _cleanup()

    chrome_proc = _launch_chrome()
    if chrome_proc:
        s["chrome_proc"] = chrome_proc

    pw = sync_playwright().start()
    browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{DEBUG_PORT}")
    context = browser.contexts[0]
    page = context.pages[0] if context.pages else context.new_page()
    s.update({"pw": pw, "browser": browser, "context": context, "page": page})
    return page, context


def _cleanup():
    s = _session
    for key in ("browser", "pw"):
        obj = s.get(key)
        if obj:
            try:
                obj.close() if key == "browser" else obj.stop()
            except Exception:
                pass
        s[key] = None
    s["page"] = None
    s["context"] = None


def _get_active_page(context, current):
    try:
        pages = context.pages
        return pages[-1] if pages else current
    except Exception:
        return current


# Extracts interactive elements and groups them by region for clarity
_INJECT_JS = """() => {
    document.querySelectorAll('[data-hid]').forEach(e => e.removeAttribute('data-hid'));

    const sels = 'a[href],button,input,textarea,select,[role="button"],[role="link"],[role="menuitem"],[role="tab"],[role="searchbox"],[role="textbox"],[role="combobox"],[role="option"],[role="checkbox"],[role="radio"],[tabindex]:not([tabindex="-1"]),[onclick],[contenteditable="true"],[contenteditable=""],#contenteditable-root,div[contenteditable],summary';

    const all = [...document.querySelectorAll(sels)];
    const visible = all.filter(el => {
        const r = el.getBoundingClientRect();
        const s = window.getComputedStyle(el);
        return r.width > 2 && r.height > 2 &&
            s.display !== 'none' && s.visibility !== 'hidden' &&
            s.opacity !== '0' && r.bottom > 0 && r.top < window.innerHeight + 100;
    });

    const seen = new Set();
    const unique = visible.filter(el => {
        const r = el.getBoundingClientRect();
        const key = el.tagName + '|' +
            (el.innerText || '').trim().slice(0, 30).replace(/\\s+/g, ' ') + '|' +
            Math.round(r.top / 8) + '|' + Math.round(r.left / 8);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    }).slice(0, 50);

    const results = [];
    unique.forEach((el, i) => {
        el.setAttribute('data-hid', String(i));
        const tag = el.tagName.toLowerCase();
        const role = el.getAttribute('role') || '';
        const type = el.getAttribute('type') || '';
        const ce = el.getAttribute('contenteditable');
        const text = (el.innerText || el.textContent || '').trim()
            .replace(/\\n+/g, ' ').replace(/\\s{2,}/g, ' ').slice(0, 50);
        const ariaLabel = el.getAttribute('aria-label') || '';
        const placeholder = el.getAttribute('placeholder') || '';
        const href = (el.getAttribute('href') || '').slice(0, 60);
        const value = (el.value || '').slice(0, 400); // Increased slice to handle longer typed texts (jokes, entries, etc.)
        const title = el.getAttribute('title') || '';
        const name = el.getAttribute('name') || '';
        const id = el.getAttribute('id') || '';
        const r = el.getBoundingClientRect();
        const region = r.top < 80 ? 'header' : (r.left > window.innerWidth * 0.65 ? 'sidebar' : 'main');
        results.push({i, tag, role, type, text, ariaLabel, placeholder, href, value, title, name, id, ce: ce !== null, region});
    });
    return results;
}"""


def _inject_labels(page):
    try:
        return page.evaluate(_INJECT_JS)
    except Exception:
        return []


def _build_element_list(elements, url, title, visible_text=""):
    lines = [f"Page: {url}", f"Title: {title}"]
    if visible_text:
        lines.append(f"Text: {visible_text[:8000]}")
    lines.append("")
    if not elements:
        lines.append("(No elements)")
        return "\n".join(lines)

    cur_region = None
    for el in elements:
        region = el.get("region", "main")
        if region != cur_region:
            cur_region = region
            lines.append(f"--- {region} ---")

        parts = [f"[{el['i']}]"]
        tag = el.get("tag", "")
        role = el.get("role", "")
        etype = el.get("type", "")
        ce = el.get("ce", False)

        desc = tag
        if role:
            desc = f"{tag}({role})"
        elif etype:
            desc = f"{tag}({etype})"
        if ce:
            desc += "[edit]"
        parts.append(desc)

        label = (
            el.get("ariaLabel")
            or el.get("text")
            or el.get("placeholder")
            or el.get("title")
            or el.get("name")
            or ""
        )
        label = label.strip()[:45]
        if label:
            parts.append(f'"{label}"')
        elid = el.get("id", "")
        if elid:
            parts.append(f'#{elid}')
        if el.get("value"):
            parts.append(f'v="{el["value"]}"')
        href = el.get("href", "")
        if href and not href.startswith("javascript") and not href.startswith("#"):
            parts.append(f"→{href[:40]}")
        lines.append(" " + " ".join(parts))

    result = "\n".join(lines)
    return result[:12000] if len(result) > 12000 else result


def _strip_thinking(text):
    if not text:
        return ""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text)
    text = re.sub(r"<think>[\s\S]*$", "", text)
    return text.strip()


def _parse_action(raw):
    text = _strip_thinking(raw)
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    text = re.sub(r"\s*```\s*$", "", text)
    text = text.strip()

    match = re.search(r"\{[^{}]*\}", text)
    if match:
        try:
            obj = json.loads(match.group())
            if "action" in obj:
                return obj
        except json.JSONDecodeError:
            pass

    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and "action" in obj:
            return obj
    except (json.JSONDecodeError, TypeError):
        pass

    return {"action": "done", "summary": "Could not parse AI response."}


def _execute_action(page, action, context):
    act = action.get("action", "")

    try:
        if act == "navigate":
            url = action.get("url", "")
            if not url.startswith("http"):
                url = "https://" + url
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            time.sleep(1)
            return True, f"Navigated to {url}", page

        elif act == "new_tab":
            url = action.get("url", "")
            if not url.startswith("http"):
                url = "https://" + url
            new_page = context.new_page()
            new_page.goto(url, wait_until="domcontentloaded", timeout=15000)
            time.sleep(1)
            page = new_page  # switch focus to the new tab
            return True, f"Opened new tab: {url}", page

        elif act == "click":
            eid = str(action.get("id", ""))

            loc = page.locator(f'[data-hid="{eid}"]')
            if loc.count() > 0:
                try:
                    loc.first.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass
                time.sleep(0.1)
                try:
                    loc.first.click(timeout=4000)
                    time.sleep(0.5)
                    page = _get_active_page(context, page)
                    return True, f"Clicked [{eid}]", page
                except Exception:
                    pass

            try:
                clicked = page.evaluate(f"""() => {{
                    const el = document.querySelector('[data-hid="{eid}"]');
                    if (!el) return false;
                    el.scrollIntoView({{block: 'center'}});
                    el.click();
                    return true;
                }}""")
                if clicked:
                    time.sleep(0.5)
                    page = _get_active_page(context, page)
                    return True, f"Clicked [{eid}]", page
            except Exception:
                pass

            try:
                box = page.evaluate(f"""() => {{
                    const el = document.querySelector('[data-hid="{eid}"]');
                    if (!el) return null;
                    el.scrollIntoView({{block: 'center'}});
                    const r = el.getBoundingClientRect();
                    return {{x: r.x + r.width / 2, y: r.y + r.height / 2}};
                }}""")
                if box:
                    page.mouse.click(box["x"], box["y"])
                    time.sleep(0.5)
                    page = _get_active_page(context, page)
                    return True, f"Clicked [{eid}]", page
            except Exception:
                pass

            return False, f"Element [{eid}] not found", page

        elif act == "type":
            eid = str(action.get("id", ""))
            text = action.get("text", "")

            loc = page.locator(f'[data-hid="{eid}"]')
            if loc.count() > 0:
                try:
                    loc.first.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass
                loc.first.click(timeout=3000)
            else:
                found = page.evaluate(f"""() => {{
                    const el = document.querySelector('[data-hid="{eid}"]');
                    if (!el) return false;
                    el.scrollIntoView({{block: 'center'}});
                    el.focus();
                    el.click();
                    return true;
                }}""")
                if not found:
                    return False, f"Input [{eid}] not found", page

            time.sleep(0.1)
            page.keyboard.press("Meta+a")
            time.sleep(0.03)
            page.keyboard.press("Backspace")
            time.sleep(0.03)
            page.keyboard.type(text, delay=15)
            time.sleep(0.2)
            return True, f"Typed '{text}' into [{eid}]", page

        elif act == "focus_and_type":
            selector = action.get("selector", "")
            text = action.get("text", "")
            if not selector:
                return False, "No selector provided", page

            try:
                page.evaluate(f"""() => {{
                    const el = document.querySelector('{selector}');
                    if (el) {{
                        el.scrollIntoView({{block: 'center'}});
                        el.focus();
                        el.click();
                    }}
                }}""")
                time.sleep(0.3)
                page.keyboard.type(text, delay=15)
                time.sleep(0.3)
                return True, f"Typed '{text}' via {selector}", page
            except Exception as e:
                return False, f"focus_and_type error: {e}", page

        elif act == "press":
            key = action.get("key", "Enter")
            page.keyboard.press(key)
            time.sleep(0.8)
            page = _get_active_page(context, page)
            return True, f"Pressed {key}", page

        elif act == "scroll":
            direction = action.get("direction", "down")
            delta = -400 if direction == "up" else 400
            page.mouse.wheel(0, delta)
            time.sleep(0.4)
            return True, f"Scrolled {direction}", page

        elif act == "wait":
            secs = min(int(action.get("seconds", 1)), 30)
            time.sleep(secs)
            return True, f"Waited {secs}s", page

        elif act == "back":
            page.go_back(wait_until="domcontentloaded", timeout=8000)
            time.sleep(0.8)
            return True, "Went back", page

        elif act == "done":
            return True, action.get("summary", "Done."), page

        else:
            return False, f"Unknown: {act}", page

    except Exception as e:
        return False, f"{act} error: {e}", page


def _web_ai_call(messages, ai_call_fn):
    """Stripped-down AI call optimized for web agent — no reasoning, minimal tokens."""
    from groq import Groq
    from dotenv import load_dotenv
    import brain

    for attempt in range(len(brain._groq_clients)):
        client = brain.get_groq_client()
        try:
            return client.chat.completions.create(
                model=brain.MODEL,
                messages=messages,
                temperature=0.05,
                max_completion_tokens=300,
                top_p=1,
                reasoning_effort="low",
                stream=False,
            )
        except Exception as e:
            if attempt < len(brain._groq_clients) - 1:
                brain.switch_groq_client()
                time.sleep(0.5)
                continue
            raise e


def run_web_task(task_description, ai_call_fn, silent=False):
    """
    Execute a browser automation task. Persistent session between calls.
    No visual labels injected — fully invisible to the user.
    """
    if not silent:
        print(f"  \033[95m⚡ Browser: {task_description}\033[0m", flush=True)

    results = []

    try:
        page, context = _ensure_browser()
        _session["page"] = page
        _session["context"] = context

        agent_messages = [
            {"role": "system", "content": _WEB_AGENT_PROMPT},
            {
                "role": "user",
                "content": (
                    f"TASK: {task_description}\n"
                    f"Current page: {page.url}\n/no_think"
                ),
            },
        ]

        last_actions = []
        completed_log = []  # running summary of what's been done
        visited_urls = set()  # track visited URLs for loop detection

        for step in range(MAX_STEPS):
            page = _get_active_page(context, page)
            _session["page"] = page

            try:
                page.wait_for_load_state("domcontentloaded", timeout=3000)
            except Exception:
                pass

            # Brief settle time after navigation for dynamic pages
            time.sleep(0.3)

            elements = _inject_labels(page)

            try:
                page_url = page.url
                page_title = page.title()
                try:
                    visible_text = page.evaluate("() => document.body.innerText").strip()
                    visible_text = " ".join(visible_text.split()[:2000])
                except Exception:
                    visible_text = ""
            except Exception:
                page_url = "unknown"
                page_title = "unknown"
                visible_text = ""

            element_list = _build_element_list(elements, page_url, page_title, visible_text)

            # Build step message with completion log so agent never forgets what's done
            step_msg = f"Step {step + 1}/{MAX_STEPS}\n{element_list}"
            if completed_log:
                step_msg += "\n\nCOMPLETED SO FAR:\n" + "\n".join(completed_log[-6:])
                step_msg += "\n(If ALL parts of the task are done, respond with done.)"
            if results:
                step_msg += f"\nPrev: {results[-1]}"
            step_msg += "\n/no_think"

            agent_messages.append({"role": "user", "content": step_msg})

            # Keep only system + task + last 4 exchanges to stay tiny
            if len(agent_messages) > 8:
                agent_messages = agent_messages[:2] + agent_messages[-4:]

            resp = _web_ai_call(agent_messages, ai_call_fn)
            raw = resp.choices[0].message.content or ""
            agent_messages.append({"role": "assistant", "content": raw})

            action = _parse_action(raw)
            action_key = json.dumps(action, sort_keys=True)

            last_actions.append(action_key)
            
            is_loop = False
            if action.get("action") != "wait":
                if len(last_actions) >= 3 and len(set(last_actions[-3:])) == 1:
                    is_loop = True # AAA pattern
                elif len(last_actions) >= 4 and last_actions[-1] == last_actions[-3] and last_actions[-2] == last_actions[-4]:
                    if '"action": "wait"' not in last_actions[-2]:
                        is_loop = True # ABAB pattern

            # URL-based loop detection: navigating back to a site we already completed work on
            if action.get("action") in ("navigate", "new_tab"):
                target_url = action.get("url", "")
                # Extract domain for comparison
                domain = re.sub(r'https?://(www\.)?', '', target_url).split('/')[0]
                if domain and domain in visited_urls and len(completed_log) >= 2:
                    is_loop = True  # Revisiting a completed site
                visited_urls.add(domain)

            if is_loop:
                if not silent:
                    print(f"    \033[91mLoop detected — stopping\033[0m")
                results.append(f"Step {step + 1}: Stopped (loop)")
                break

            if not silent:
                print(f"    \033[2mStep {step + 1}: {json.dumps(action)}\033[0m", flush=True)

            success, msg, page = _execute_action(page, action, context)
            _session["page"] = page
            step_summary = f"{action.get('action', '?')}: {msg}"
            results.append(f"Step {step + 1}: {step_summary}")
            completed_log.append(f"✓ {step_summary}")

            if action.get("action") == "done":
                break

            if not success:
                results[-1] += " [FAILED]"

            time.sleep(0.1)

        for r in reversed(results):
            if "done" in r.lower() and "→" in r:
                return r.split("→", 1)[-1].strip()
        return results[-1] if results else "No actions taken."

    except Exception as e:
        import traceback
        traceback.print_exc()
        return f"Web automation error: {e}"


def close_browser():
    """Fully close browser session."""
    _cleanup()
    if _session.get("chrome_proc"):
        try:
            _session["chrome_proc"].terminate()
        except Exception:
            pass
        _session["chrome_proc"] = None