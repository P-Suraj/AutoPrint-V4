// Each building block renders, says what it is to a screen reader, and answers a press.
import { fireEvent, render, screen } from "@testing-library/react-native";
import { ThemeProvider, palettes } from "../theme";
import {
  Button, Card, FadeInUp, Field, Icon, Money, Note, PressableScale, Screen, Segmented, Skeleton, StatusTrack, Stepper, Text, TopBar,
  formatMoney, haptic, stepsDone,
} from "./index";

jest.mock("expo-router", () => ({ router: { canGoBack: jest.fn(() => false), back: jest.fn(), replace: jest.fn(), push: jest.fn() } }));
jest.mock("react-native-safe-area-context", () => ({ useSafeAreaInsets: () => ({ top: 24, bottom: 16, left: 0, right: 0 }) }));
jest.mock("expo-haptics", () => ({
  impactAsync: jest.fn(async () => undefined), notificationAsync: jest.fn(async () => undefined),
  ImpactFeedbackStyle: { Light: "light" }, NotificationFeedbackType: { Success: "success", Warning: "warning" },
}));

describe("money", () => {
  it("shows paise as rupees, whole when it can", () => {
    expect([formatMoney(600), formatMoney(1250), formatMoney(0), formatMoney(5), formatMoney(30_000_000)]).toEqual(["₹6", "₹12.50", "₹0", "₹0.05", "₹3,00,000"]);
  });
  it("a refund shown as a negative keeps its sign", () => { expect(formatMoney(-650)).toBe("-₹6.50"); });
  it("never shows a wrong amount for something that is not whole paise", () => {
    expect([formatMoney(12.5), formatMoney(NaN), formatMoney(Infinity)]).toEqual(["–", "–", "–"]);
  });
  it("renders and is read as rupees", async () => {
    await render(<Money paise={1250} variant="heading" />);
    expect(screen.getByText("₹12.50")).toBeTruthy();
    expect(screen.getByLabelText("12.50 rupees")).toBeTruthy();
  });
});

describe("building blocks", () => {
  it("Text: every variant, headings announced as headings", async () => {
    await render(<>{(["title", "heading", "body", "meta", "eyebrow", "code"] as const).map((v) => <Text key={v} variant={v}>{v}</Text>)}</>);
    expect(screen.getAllByRole("header")).toHaveLength(2);
    expect(screen.getByText("code")).toBeTruthy();
  });

  it("Button: pressed once, with a role and a label", async () => {
    const onPress = jest.fn();
    await render(<Button variant="primary" label="Send to shop" onPress={onPress} />);
    await fireEvent.press(screen.getByRole("button", { name: "Send to shop" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it("Button: loading or disabled ignores presses and says so", async () => {
    const onPress = jest.fn();
    await render(<><Button label="Sending" loading onPress={onPress} /><Button variant="danger" label="Cancel" disabled onPress={onPress} /><Button variant="link" label="More" /></>);
    await fireEvent.press(screen.getByRole("button", { name: "Sending" }));
    await fireEvent.press(screen.getByRole("button", { name: "Cancel" }));
    expect(onPress).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Sending" }).props.accessibilityState).toMatchObject({ busy: true, disabled: true });
  });

  it("PressableScale and Icon", async () => {
    const onPress = jest.fn();
    await render(<PressableScale accessibilityLabel="Open Test Shop" onPress={onPress}><Icon name="printer" /></PressableScale>);
    await fireEvent.press(screen.getByLabelText("Open Test Shop"));
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it("Card, Note and FadeInUp show what is inside; an error is an alert", async () => {
    await render(<Card><Note>Info</Note><Note tone="warn" title="Closed">Warn</Note><Note tone="error">Could not reach AutoPrint.</Note><FadeInUp><Text>Arrived</Text></FadeInUp></Card>);
    expect(screen.getByRole("alert")).toBeTruthy();
    for (const t of ["Info", "Closed", "Warn", "Could not reach AutoPrint.", "Arrived"]) expect(screen.getByText(t)).toBeTruthy();
  });

  it("Field: label, hint, error, and typing", async () => {
    const onChangeText = jest.fn();
    await render(<Field label="Shop code" hint="On the shop's sign" error="Not a shop code." variant="code" value="TS" onChangeText={onChangeText} />);
    await fireEvent.changeText(screen.getByLabelText("Shop code"), "TST001");
    expect(onChangeText).toHaveBeenCalledWith("TST001");
    expect(screen.getByText("On the shop's sign")).toBeTruthy();
    expect(screen.getByText("Not a shop code.")).toBeTruthy();
  });

  it("Stepper: stays between 1 and 100, by button or by typing", async () => {
    const onChange = jest.fn();
    const view = await render(<Stepper label="Copies" value={1} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "Fewer copies" }).props.accessibilityState).toMatchObject({ disabled: true });
    await fireEvent.press(screen.getByRole("button", { name: "More copies" }));
    expect(onChange).toHaveBeenLastCalledWith(2);
    await fireEvent.changeText(screen.getByLabelText("Copies"), "250");
    expect(onChange).toHaveBeenLastCalledWith(100);
    await fireEvent.changeText(screen.getByLabelText("Copies"), "0");
    expect(onChange).toHaveBeenCalledTimes(2);                       // 0 is clamped to 1, which is already the value
    await view.rerender(<Stepper label="Copies" value={100} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "More copies" }).props.accessibilityState).toMatchObject({ disabled: true });
  });

  it("Segmented: choosing, and not choosing when disabled", async () => {
    const onChange = jest.fn();
    const options = [{ value: "bw", label: "Black and white", hint: "₹2 a side" }, { value: "colour", label: "Colour" }, { value: "x", label: "Third" }];
    const view = await render(<Segmented label="Colour" value="bw" options={options} onChange={onChange} />);
    expect(screen.getByRole("radio", { name: "Black and white, ₹2 a side" }).props.accessibilityState).toMatchObject({ checked: true });
    await fireEvent.press(screen.getByRole("radio", { name: "Colour" }));
    expect(onChange).toHaveBeenCalledWith("colour");
    await view.rerender(<Segmented label="Colour" value="bw" options={options} onChange={onChange} disabled />);
    await fireEvent.press(screen.getByRole("radio", { name: "Colour" }));
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("Skeleton renders", async () => {
    await render(<Skeleton width="60%" height={20} />);
    expect(screen.toJSON()).toBeTruthy();
  });

  it("StatusTrack: four steps, and words for where the order is", async () => {
    const view = await render(<StatusTrack done={1} />);
    for (const s of ["Sent", "Approved", "Printer", "Collect"]) expect(screen.getByText(s)).toBeTruthy();
    expect(screen.getByLabelText("Done: Sent. Next: Approved")).toBeTruthy();
    await view.rerender(<StatusTrack done={4} />);
    expect(screen.getByLabelText("All steps done. Ready to collect.")).toBeTruthy();
    await view.rerender(<StatusTrack done={0} />);
    expect(screen.getByLabelText("Next step: Sent")).toBeTruthy();
  });

  it("stepsDone follows the website's rule", () => {
    expect([stepsDone("awaiting_approval"), stepsDone("approved"), stepsDone("printing"), stepsDone("completed")]).toEqual([1, 2, 2, 4]);
    expect([stepsDone("rejected"), stepsDone("cancelled"), stepsDone("failed"), stepsDone("awaiting_payment")]).toEqual([null, null, null, null]);
  });

  it("Screen and TopBar: brand bar, a title with Back, and a pinned footer", async () => {
    const { router } = jest.requireMock("expo-router") as { router: { replace: jest.Mock } };
    await render(<Screen topBar={<TopBar back title="Your order" />} footer={<Button label="Pay" />}><Text>Inside</Text></Screen>);
    expect(screen.getByText("Inside")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Pay" })).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Back" }));
    expect(router.replace).toHaveBeenCalledWith("/");                // nothing to go back to: home
    await render(<Screen scroll={false} topBar={<TopBar />}><Text>Still</Text></Screen>);
    expect(screen.getByText("AutoPrint")).toBeTruthy();
  });

  it("dark theme uses the dark palette", async () => {
    await render(<ThemeProvider scheme="dark"><Text testID="t">Dark</Text></ThemeProvider>);
    expect(screen.getByTestId("t")).toHaveStyle({ color: palettes.dark.ink });
  });

  it("haptic never throws", () => {
    expect(() => { haptic(); haptic("success"); haptic("warning"); }).not.toThrow();
  });
});
