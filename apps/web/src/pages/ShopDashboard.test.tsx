// The two payment settings on the shopkeeper's page: online payments (only once AutoPrint has linked the shop's payment
// account) and the print mode (printing by itself exists only together with online payments).
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("qrcode", () => ({ default: { toDataURL: vi.fn(async () => "data:image/png;base64,AA==") } }));
vi.mock("../api", async (original) => {
  const real = await original<typeof import("../api")>();
  return { ...real, shopApi: { ...real.shopApi, me: vi.fn(), devices: vi.fn(), settings: vi.fn(), saveSettings: vi.fn() } };
});

import { shopApi, type Schemas } from "../api";
import ShopDashboard from "./ShopDashboard";

const KEY = "a".repeat(64);
const table: Schemas["RateTable"] = { simplex: [{ from_sides: 1, to_sides: null, paise_per_side: 200 }], duplex: [{ from_sides: 1, to_sides: null, paise_per_side: 150 }] };
const settings = (extra: Partial<Schemas["ShopSettings"]> = {}): Schemas["ShopSettings"] => ({
  shop_code: "TST001", shop_name: "Test Shop", color_enabled: true, bw: table, color: table, rate_card_version: 1,
  payments_available: true, online_payments: false, print_mode: "manual", ...extra,
});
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
  saveSettings.mockReset();
  saveSettings.mockImplementation(async (_key, body) => settings({ online_payments: !!body.online_payments, print_mode: body.print_mode ?? "manual" }));
});
afterEach(() => { cleanup(); });

describe("payment settings on the shop dashboard", () => {
  it("without a linked payment account both settings are off and cannot be changed, and saving sends nothing about payments", async () => {
    await open(settings({ payments_available: false }));
    expect(screen.getByText("Not set up yet. Ask AutoPrint to link your payment account.")).toBeTruthy();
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
});
