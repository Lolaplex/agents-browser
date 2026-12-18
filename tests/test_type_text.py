import asyncio
import json

from agents_browser.cdp import CDPClient


def test_type_text_normal_input_and_combobox_focus_redirect(tmp_path):
    async def run():
        client = CDPClient(
            user_data_dir=str(tmp_path / "host" / "browser" / "profiles" / "type-text"),
            headless=True,
            session="type-text-test",
        )
        try:
            await client.open("about:blank")
            await client.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
            await client.evaluate(
                """
                document.body.innerHTML = `
                    <input id="normal" value="old">
                    <input id="trigger" placeholder="Where from?" value="">
                    <input id="overlay" value="prefill" style="display:none">
                `;
                window.enterEvents = [];
                const trigger = document.querySelector('#trigger');
                const overlay = document.querySelector('#overlay');
                trigger.addEventListener('focus', () => {
                    overlay.style.display = 'block';
                    setTimeout(() => overlay.focus(), 0);
                });
                document.addEventListener('keydown', event => {
                    if (event.key === 'Enter') window.enterEvents.push(event.target.id);
                });
                window.__agents_refs = {7: trigger};
                """
            )

            normal_result = await client.type_text("#normal", "Munich", press_enter=True)
            assert normal_result == "Typed 'Munich' into <input> ('#normal')"
            normal_state = json.loads(await client.evaluate(
                "JSON.stringify({value: document.querySelector('#normal').value, enters: window.enterEvents})"
            ))
            assert normal_state == {"value": "oldMunich", "enters": ["normal"]}

            redirect_result = await client.type_text("@7", "Berlin", clear=True, press_enter=True)
            assert redirect_result == "Typed 'Berlin' into <input> ('@7')"
            redirect_state = json.loads(await client.evaluate(
                """
                JSON.stringify({
                    trigger: document.querySelector('#trigger').value,
                    overlay: document.querySelector('#overlay').value,
                    active: document.activeElement.id,
                    enters: window.enterEvents,
                })
                """
            ))
            assert redirect_state == {
                "trigger": "",
                "overlay": "Berlin",
                "active": "overlay",
                "enters": ["normal", "overlay"],
            }
        finally:
            await client.close()

    asyncio.run(run())
