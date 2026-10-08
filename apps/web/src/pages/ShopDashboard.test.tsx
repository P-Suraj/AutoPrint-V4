// The two payment settings on the shopkeeper's page: online payments (only once AutoPrint has linked the shop's payment
// account) and the print mode (printing by itself exists only together with online payments).
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("qrcode", () => ({ default: { toDataURL: vi.fn(async () => "data:image/png;base64,AA==") } }));
vi.mock("../api", async (original) => {
  const real = await original<typeof import("../api")>();
  return { ...real, shopApi: { ...real.shopApi, me: vi.fn(), devices: vi.fn(), settings: vi.fn(), saveSettings: vi.fn(), setUpi: vi.fn() } };
});

import QRCode from "qrcode";
import { ApiError, shopApi, type Schemas } from "../api";
import ShopDashboard, { upiCheckLink, upiIdProblem } from "./ShopDashboard";

const KEY = "a".repeat(64);
const table: Schemas["RateTable"] = { simplex: [{ from_sides: 1, to_sides: null, paise_per_side: 200 }], duplex: [{ from_sides: 1, to_sides: null, paise_per_side: 150 }] };
const settings = (extra: Partial<Schemas["ShopSettings"]> = {}): Schemas["ShopSettings"] => ({
  shop_code: "TST001", shop_name: "Test Shop", color_enabled: true, bw: table, color: table, rate_card_version: 1,
  payments_available: true, online_payments: false, print_mode: "manual",
  payment_rail: "verified", auto_available: true, payments_can_be_set_up: true, upi_id: null, upi_payee_name: null, ...extra,
});
// a shop that is paid on its own UPI ID: payments are possible, printing by itself is not
const upiShop = (extra: Partial<Schemas["ShopSettings"]> = {}) =>
  settings({ payment_rail: "upi_direct", auto_available: false, upi_id: "testshop@okaxis", upi_payee_name: "Test Shop", ...extra });
// a shop with nothing set up yet
const newShop = (extra: Partial<Schemas["ShopSettings"]> = {}) => settings({ payments_available: false, payment_rail: null, auto_available: false, ...extra });
const setUpi = vi.mocked(shopApi.setUpi);
const toDataURL = vi.mocked(QRCode.toDataURL) as unknown as ReturnType<typeof vi.fn>;
const upiBlock = () => within(screen.getByRole("group", { name: "Get paid by UPI" }));
const typeUpi = (id: string) => fireEvent.change(upiBlock().getByLabelText(/Your UPI ID/), { target: { value: id } });
const saveUpi = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save UPI ID" })); });
const saveSettings = vi.mocked(shopApi.saveSettings);

const group = (name: string) => screen.getByRole("radiogroup", { name });
const choice = (groupName: string, label: string) => within(group(groupName)).getByRole("radio", { name: label }) as HTMLInputElement;
const save = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save" })); });
async function open(s: Schemas["ShopSettings"]) {
  vi.mocked(shopApi.settings).mockResolvedValue(s);
  render(<MemoryRouter><ShopDashboard /></MemoryRouter>);
  await act(async () => { await Promise.resolve(); });
  await screen.findByRole("radiogroup", { name: "Online payments" });
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("ap_shop_key", KEY);
  vi.mocked(shopApi.me).mockResolvedValue({ shop_code: "TST001", shop_name: "Test Shop" });
  vi.mocked(shopApi.devices).mockResolvedValue({ devices: [] });
  saveSettings.mockReset(); setUpi.mockReset(); toDataURL.mockClear();
  saveSettings.mockImplementation(async (_key, body) => settings({ online_payments: !!body.online_payments, print_mode: body.print_mode ?? "manual" }));
});
afterEach(() => { cleanup(); });

describe("payment settings on the shop dashboard", () => {
  it("where the server has no payment service there is one quiet line and no form; both settings are off, and saving sends nothing about payments", async () => {
    await open(newShop({ payments_can_be_set_up: false }));
    expect(screen.getByText("Online payment is not available yet.")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Get paid by UPI" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save UPI ID" })).toBeNull();
    expect(choice("Online payments", "Pay at the counter").checked).toBe(true);
    expect(choice("Online payments", "Pay online").disabled).toBe(true);
    expect(choice("Print mode", "I approve every request").checked).toBe(true);
    expect(choice("Print mode", "Print by itself once paid").disabled).toBe(true);
    await save();
    expect(saveSettings).toHaveBeenCalledTimes(1);
    expect(saveSettings.mock.calls[0][1]).not.toHaveProperty("online_payments");
    expect(saveSettings.mock.calls[0][1]).not.toHaveProperty("print_mode");
  });

  it("printing by itself can be chosen only once online payments are on, and both are saved together", async () => {
    await open(settings());
    expect(choice("Online payments", "Pay online").disabled).toBe(false);
    expect(choice("Print mode", "Print by itself once paid").disabled).toBe(true);
    fireEvent.click(choice("Online payments", "Pay online"));
    expect(choice("Print mode", "Print by itself once paid").disabled).toBe(false);
    fireEvent.click(choice("Print mode", "Print by itself once paid"));
    expect(screen.getByText("A paid request prints without anyone pressing Approve, so keep the printer ready.")).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][0]).toBe(KEY);
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ online_payments: true, print_mode: "auto", shop_name: "Test Shop" });
    expect(screen.getByText("Saved")).toBeTruthy();
  });

  it("switching online payments off puts the print mode back to approving every request", async () => {
    await open(settings({ online_payments: true, print_mode: "auto" }));
    expect(choice("Online payments", "Pay online").checked).toBe(true);
    expect(choice("Print mode", "Print by itself once paid").checked).toBe(true);
    fireEvent.click(choice("Online payments", "Pay at the counter"));
    expect(choice("Print mode", "I approve every request").checked).toBe(true);
    expect(choice("Print mode", "Print by itself once paid").disabled).toBe(true);
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ online_payments: false, print_mode: "manual" });
  });

  it("a shop on a verified payment account is not asked for a UPI ID", async () => {
    await open(settings());
    expect(screen.queryByRole("group", { name: "Get paid by UPI" })).toBeNull();
    expect(screen.getByText("Customers pay you at the counter, as now.")).toBeTruthy();
    fireEvent.click(choice("Online payments", "Pay online"));
    expect(screen.getByText("Customers pay on their phone after sending. You see a request once it is paid.")).toBeTruthy();
    expect(screen.getByText("Nothing prints until you press Approve.")).toBeTruthy();
  });
});

describe("getting paid by UPI: the shopkeeper's whole set-up", () => {
  it("offers two fields and one button, with the shop's name already filled in, and payments stay off until an ID is saved", async () => {
    await open(newShop());
    expect((upiBlock().getByLabelText(/Your UPI ID/) as HTMLInputElement).placeholder).toBe("yourshop@okaxis");
    expect(upiBlock().getByText("It is printed on your UPI scanner or shown in your UPI app.")).toBeTruthy();
    expect((upiBlock().getByLabelText("Name customers will see") as HTMLInputElement).value).toBe("Test Shop");
    expect(choice("Online payments", "Pay online").disabled).toBe(true);
    expect(screen.getByText("Save your UPI ID first. Then you can switch this on.")).toBeTruthy();
    expect(toDataURL.mock.calls.some(([text]) => String(text).startsWith("upi://"))).toBe(false);   // nothing to check yet
  });

  it("saves the ID, then shows it with a QR code to check it is the shopkeeper's own, and online payments can be switched on", async () => {
    setUpi.mockResolvedValue(upiShop({ upi_id: "ravi.prints@okaxis", upi_payee_name: "Ravi Prints" }));
    await open(newShop());
    typeUpi("  ravi.prints@okaxis ");
    fireEvent.change(upiBlock().getByLabelText("Name customers will see"), { target: { value: "Ravi Prints" } });
    await saveUpi();
    expect(setUpi).toHaveBeenCalledWith(KEY, { upi_id: "ravi.prints@okaxis", payee_name: "Ravi Prints" });
    expect(upiBlock().getByText("ravi.prints@okaxis")).toBeTruthy();
    expect(upiBlock().getByText("UPI ID saved. Check it once with your phone.")).toBeTruthy();
    expect(upiBlock().getByText("Scan this with your own phone. If your UPI app shows your name, it is right. Do not pay.")).toBeTruthy();
    expect(upiBlock().getByText("Check that this UPI ID is yours").closest("details")?.open).toBe(true);
    expect(await upiBlock().findByAltText("QR code to check your UPI ID")).toBeTruthy();
    expect(toDataURL.mock.calls.map(([text]) => text)).toContain("upi://pay?pa=ravi.prints@okaxis&pn=Ravi%20Prints&cu=INR");
    expect(screen.queryByRole("button", { name: "Save UPI ID" })).toBeNull();
    // the rest of the panel was not saved or reset by this, and payments can now be chosen
    expect(saveSettings).not.toHaveBeenCalled();
    expect(choice("Online payments", "Pay online").disabled).toBe(false);
    fireEvent.click(choice("Online payments", "Pay online"));
    expect(screen.getByText("Customers pay your UPI ID from their phone before they come. You check the money arrived, then approve.")).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ online_payments: true, print_mode: "manual" });
  });

  it("saving a UPI ID leaves prices that were typed but not saved as they are", async () => {
    setUpi.mockResolvedValue(upiShop());
    await open(newShop());
    const price = screen.getAllByLabelText(/: price per side/)[0] as HTMLInputElement;
    fireEvent.change(price, { target: { value: "7" } });
    typeUpi("testshop@okaxis");
    await saveUpi();
    expect(price.value).toBe("7");
  });

  it("a malformed ID is caught before anything is sent, and says what is wrong in plain words", async () => {
    await open(newShop());
    for (const [typed, said] of [
      ["", "Type your UPI ID."],
      ["ravi prints@okaxis", "A UPI ID has no spaces. Check it and type it again."],
      ["9876543210", "A UPI ID has an @ in it, like yourshop@okaxis."],
      ["ravi@", "That UPI ID does not look right. It looks like name@bank."],
      ["@okaxis", "That UPI ID does not look right. It looks like name@bank."],
      ["ravi@@okaxis", "That UPI ID does not look right. It looks like name@bank."],
    ]) {
      typeUpi(typed);
      await saveUpi();
      expect(upiBlock().getByRole("alert").textContent).toBe(said);
    }
    expect(setUpi).not.toHaveBeenCalled();
    for (const good of ["ravi@okaxis", "9876543210@ybl", "ravi.prints-1@oksbi", "shop_2@paytm"]) expect(upiIdProblem(good)).toBeNull();
    expect(upiCheckLink("a.b@okaxis", "A & B Xerox")).toBe("upi://pay?pa=a.b@okaxis&pn=A%20%26%20B%20Xerox&cu=INR");
  });

  it("a refusal from the server is shown in the server's words and the form stays for another try", async () => {
    await open(newShop());
    typeUpi("ravi@okaxis");
    setUpi.mockRejectedValueOnce(new ApiError("invalid_upi_id", "That UPI ID does not look right. It looks like name@bank.", 422));
    await saveUpi();
    expect(upiBlock().getByRole("alert").textContent).toBe("That UPI ID does not look right. It looks like name@bank.");
    setUpi.mockRejectedValueOnce(new ApiError("payments_unavailable", "Online payment is not available right now. Please try again shortly.", 503));
    await saveUpi();
    expect(upiBlock().getByRole("alert").textContent).toBe("Online payment is not available right now. Please try again shortly.");
    expect(screen.getByRole("button", { name: "Save UPI ID" })).toHaveProperty("disabled", false);
    expect(choice("Online payments", "Pay online").disabled).toBe(true);
  });

  it("a saved ID is shown with a quiet Change and its check, which stays there folded away", async () => {
    await open(upiShop({ online_payments: true }));
    expect(upiBlock().getByText("testshop@okaxis")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save UPI ID" })).toBeNull();
    expect(upiBlock().getByText("Check that this UPI ID is yours").closest("details")?.open).toBe(false);
    expect(await upiBlock().findByAltText("QR code to check your UPI ID")).toBeTruthy();
    expect(toDataURL.mock.calls.map(([text]) => text)).toContain("upi://pay?pa=testshop@okaxis&pn=Test%20Shop&cu=INR");
    fireEvent.click(upiBlock().getByRole("button", { name: "Change" }));
    expect((upiBlock().getByLabelText(/Your UPI ID/) as HTMLInputElement).value).toBe("testshop@okaxis");
    fireEvent.click(upiBlock().getByRole("button", { name: "Keep the old one" }));
    expect(upiBlock().getByText("testshop@okaxis")).toBeTruthy();
    expect(setUpi).not.toHaveBeenCalled();
  });

  it("with a UPI ID printing by itself cannot be chosen, says why, and is never sent", async () => {
    await open(upiShop({ online_payments: true, print_mode: "auto" }));          // even if the server still held "auto"
    expect(choice("Online payments", "Pay online").checked).toBe(true);
    expect(choice("Print mode", "I approve every request").checked).toBe(true);
    expect(choice("Print mode", "Print by itself once paid").disabled).toBe(true);
    expect(screen.getByText("Printing by itself needs payments that are confirmed automatically. With a UPI ID you confirm each one yourself.")).toBeTruthy();
    await save();
    expect(saveSettings.mock.calls[0][1]).toMatchObject({ online_payments: true, print_mode: "manual" });
  });
});
