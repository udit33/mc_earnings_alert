from playwright.sync_api import sync_playwright

URL = "https://www.moneycontrol.com/"


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(URL, wait_until="domcontentloaded")
        print("Login to Moneycontrol in the opened browser, then come back here.")
        input("Press Enter after login is complete...")
        context.storage_state(path="storage_state.json")
        print("Saved storage_state.json")
        browser.close()


if __name__ == "__main__":
    main()
