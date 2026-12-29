import { createHmac } from "node:crypto";
import { expect, Page, test } from "@playwright/test";

async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByRole("button", { name: "Continue as demo user" }).click();
  await expect(page).not.toHaveURL(/\/login$/);
  // the app reopens the last workspace, so ask for the chooser explicitly
  await page.goto("/workspaces?choose=1");
  await expect(page.getByRole("heading", { name: "Choose a workspace" })).toBeVisible();
}

async function open(page: Page, company: string) {
  await page.getByRole("link", { name: new RegExp(company) }).click();
  await expect(page.getByRole("heading", { name: "Hello, Alex." })).toBeVisible();
}

test("protected pages send visitors to sign in", async ({ page }) => {
  await page.goto("/workspaces");
  await expect(page).toHaveURL(/\/login$/);
});

test("create a ticket, assign it and find it in the ledger", async ({ page }) => {
  await signIn(page);
  await open(page, "Acme Technologies");
  const subject = `Dock not charging ${Date.now()}`;
  await page.getByRole("button", { name: "New ticket" }).click();
  await page.getByLabel("Subject").fill(subject);
  await page.getByLabel("Description").fill("The dock stopped charging.");
  await page.getByRole("button", { name: "Create ticket" }).click();
  await page.getByRole("button", { name: new RegExp(subject) }).click();
  await page.getByLabel("Assign to").selectOption({ label: "Maya Chen" });
  await expect(page.getByRole("heading", { name: /assigned/ })).toBeVisible();
  await page.getByRole("button", { name: "Close", exact: true }).first().click();
  await page.goto(page.url().replace(/\/(all)?$/, "") + "/ledger");
  await expect(page.getByText("Hash chain intact")).toBeVisible();
  await expect(page.getByRole("button", { name: /assign_ticket/ }).first()).toBeVisible();
});

test("switching company changes data and permissions", async ({ page }) => {
  await signIn(page);
  await open(page, "Northstar Labs");
  await expect(page.getByText("Email sync issue")).toBeVisible();
  await expect(page.getByText("VPN connection failed")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Verification ledger" })).toHaveCount(0);
});

test("command palette navigates", async ({ page }) => {
  await signIn(page);
  await open(page, "Acme Technologies");
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByPlaceholder("Type a command").fill("contracts");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Tool contracts" })).toBeVisible();
});

test("the AI console reports failure honestly when no model is running", async ({ page }) => {
  test.skip(!!process.env.TW_MODEL_UP, "a model is serving");
  await signIn(page);
  await open(page, "Acme Technologies");
  await page.getByRole("link", { name: "AI console", exact: true }).click();
  await page.getByLabel("Helpdesk request").fill("Assign ticket T-0002 to E-002");
  await page.getByRole("button", { name: "Run pipeline" }).click();
  await expect(page.getByRole("heading", { name: /Result: failed/ })).toBeVisible({ timeout: 30_000 });
});

test("light and dark toggle is remembered", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/login");
  await page.getByRole("button", { name: "Switch to dark mode" }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Switch to light mode" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

test("an asset problem becomes a ticket only after approval, and appears in the report", async ({ page }) => {
  await signIn(page);
  await open(page, "Acme Technologies");
  const base = new URL(page.url()).pathname;
  const name = `Backup licence ${Date.now()}`;
  await page.goto(`${base}/assets`);
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Expires on").fill("2020-01-01");
  await page.getByRole("button", { name: "Add asset" }).click();
  await expect(page.getByText(name)).toBeVisible();
  await page.goto(`${base}/approvals`);
  await page.getByRole("button", { name: "Scan now" }).click();
  const row = page.locator(".step", { hasText: `${name}: expiry` });
  await row.getByRole("button", { name: "Create ticket" }).click();
  await expect(row.getByText(/T-\d{4}/)).toBeVisible();
  await page.goto(`${base}/report`);
  await expect(page.getByRole("button", { name: "Save as PDF" })).toBeEnabled();
  await expect(page.locator(".sheet").getByText(`${name}: expiry`)).toBeVisible();
});

test("local account starts empty, AEGIS opens for the demo owner", async ({ page }) => {
  await page.goto("/signup");
  await page.getByLabel("Email").fill(`e2e${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("local-test-password-1");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).not.toHaveURL(/\/signup$/);
  await page.goto("/workspaces?choose=1");
  await expect(page.getByRole("link", { name: /Acme Technologies/ })).toHaveCount(0);

  await page.evaluate(() => sessionStorage.clear());
  await signIn(page);
  await open(page, "Acme Technologies");
  await page.getByRole("link", { name: "AEGIS" }).click();
  await expect(page.getByRole("heading", { name: "AEGIS" })).toBeVisible();
  for (const tab of ["Traffic", "Anomalies", "Protection", "Incidents", "Audit", "Command center"]) {
    await page.getByRole("tab", { name: new RegExp(`^${tab}`) }).click();
  }
  await expect(page.getByRole("heading", { name: "Topology" })).toBeVisible();
});

// RFC 6238, so the test can play the part of the authenticator app
function totp(secret: string, offset = 0) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + offset));
  const mac = createHmac("sha1", key).update(counter).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

test("authenticator codes and a passkey protect a local account", async ({ page }) => {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", { options: { protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });
  const email = `mfa${Date.now()}@example.com`, password = "local-test-password-1";
  const panel = (title: string) => page.locator("section.panel", { has: page.getByRole("heading", { name: title }) });
  const fill = async () => { await page.getByLabel("Email").fill(email); await page.getByLabel("Password").fill(password); };

  await page.goto("/signup");
  await fill();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).not.toHaveURL(/\/signup$/);
  await page.goto("/account");

  await panel("Passkeys").getByLabel("Your password").fill(password);
  await panel("Passkeys").getByRole("button", { name: "Add passkey" }).click();
  await expect(panel("Passkeys").getByRole("button", { name: "Remove" })).toBeVisible();

  const codes = panel("Authenticator codes");
  await codes.getByLabel("Your password").fill(password);
  await codes.getByRole("button", { name: "Set up" }).click();
  const secret = (await page.getByTestId("secret").textContent())!;
  await codes.getByLabel("Code from the app").fill(totp(secret));
  await codes.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByTestId("recovery")).toBeVisible();

  await panel("Sessions").getByRole("button", { name: "Sign out everywhere" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await fill();
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByLabel("Authenticator or recovery code").fill(totp(secret, 1));
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page).not.toHaveURL(/\/login$/);

  await page.evaluate(() => sessionStorage.clear());
  await page.goto("/login");
  await page.getByRole("button", { name: "Sign in with a passkey" }).click();
  await expect(page).not.toHaveURL(/\/login$/);
});

test("product page: gates, demo and early access", async ({ page }) => {
  await page.goto("/product");
  await expect(page.getByRole("heading", { name: "Every change, checked twice." })).toBeVisible();
  await page.getByRole("button", { name: "Step inside" }).click();
  await expect(page.getByRole("button", { name: "Preview", exact: true })).toHaveAttribute("aria-current", "true");

  const gate = (name: string) => page.locator("#demo li", { hasText: name });
  await page.getByRole("button", { name: "A sensitive one" }).click();
  await page.getByRole("button", { name: "Send it through" }).click();
  await page.getByRole("button", { name: "Decline" }).click();
  await expect(gate("Approval")).toContainText("Nothing was written");
  await expect(gate("Ledger")).toHaveAttribute("data-mark", "");
  await page.getByRole("button", { name: "One with a hidden bug" }).click();
  await page.getByRole("button", { name: "Send it through" }).click();
  await expect(gate("Second check")).toHaveAttribute("data-mark", "no", { timeout: 9000 });

  // the server side is covered by test_platform; here it answers without storing anything
  let status = 500, sent: unknown;
  await page.route("**/early-access", (r) => { sent = r.request().postDataJSON(); return r.fulfill({ status, json: {}, headers: { "Access-Control-Allow-Origin": "*" } }); });
  await page.getByLabel("Name", { exact: true }).fill("Kim");
  await page.getByLabel("Work email").fill("kim@example.com");
  const form = page.locator("#access form");
  await form.getByRole("button").click();
  await expect(form.getByRole("alert")).toContainText("was not saved");
  status = 202;
  await form.getByRole("button").click();
  await expect(page.getByText("Your request is in.")).toBeVisible();
  expect(sent).toEqual({ name: "Kim", email: "kim@example.com", company: "", note: "", website: "" });
});
