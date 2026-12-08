// The scan screen with a pretend camera: what the phone's permission answer leads to, and what a scanned code does.
import { Linking } from "react-native";
import { act, fireEvent, render, screen } from "@testing-library/react-native";
import Scan from "../../app/scan";

type Permission = { granted: boolean; status: string; canAskAgain: boolean; expires: "never" } | null;
type CameraProps = { enableTorch?: boolean; barcodeScannerSettings?: { barcodeTypes: string[] }; onBarcodeScanned?: (e: { data: string }) => void };
const mockCamera: { permission: Permission; request: jest.Mock; props: CameraProps | null } = { permission: null, request: jest.fn(), props: null };

jest.mock("expo-camera", () => {
  const React = jest.requireActual("react");
  const { View } = jest.requireActual("react-native");
  return {
    CameraView: (props: CameraProps) => { mockCamera.props = props; return React.createElement(View, { testID: "camera" }); },
    useCameraPermissions: () => [mockCamera.permission, mockCamera.request, jest.fn()],
  };
});
jest.mock("expo-router", () => ({
  router: { canGoBack: jest.fn(() => false), back: jest.fn(), replace: jest.fn(), push: jest.fn() },
  useIsFocused: () => true,
}));
jest.mock("react-native-safe-area-context", () => ({ useSafeAreaInsets: () => ({ top: 24, bottom: 16, left: 0, right: 0 }) }));
jest.mock("expo-haptics", () => ({
  impactAsync: jest.fn(async () => undefined), notificationAsync: jest.fn(async () => undefined),
  ImpactFeedbackStyle: { Light: "light" }, NotificationFeedbackType: { Success: "success", Warning: "warning" },
}));

const { router } = jest.requireMock("expo-router") as { router: { canGoBack: jest.Mock; back: jest.Mock; replace: jest.Mock } };
const haptics = jest.requireMock("expo-haptics") as { notificationAsync: jest.Mock };
const permission = (granted: boolean, status: string, canAskAgain: boolean): Permission => ({ granted, status, canAskAgain, expires: "never" });
const scan = (data: string) => act(async () => { mockCamera.props?.onBarcodeScanned?.({ data }); });

beforeEach(() => {
  jest.clearAllMocks();
  mockCamera.props = null;
  mockCamera.permission = permission(true, "granted", true);
  mockCamera.request = jest.fn(async () => permission(false, "denied", false));
  router.canGoBack.mockReturnValue(false);
});
afterEach(() => { jest.useRealTimers(); });

describe("scan: the camera permission", () => {
  it("asks once when the phone has never been asked, and shows no camera meanwhile", async () => {
    mockCamera.permission = permission(false, "undetermined", true);
    const view = await render(<Scan />);
    expect(mockCamera.request).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("camera")).toBeNull();
    await view.rerender(<Scan />);
    expect(mockCamera.request).toHaveBeenCalledTimes(1);
  });

  it("refused for good: one sentence, the way back to typing, and the phone's settings", async () => {
    mockCamera.permission = permission(false, "denied", false);
    const openSettings = jest.spyOn(Linking, "openSettings").mockResolvedValue(undefined);
    await render(<Scan />);
    expect(mockCamera.request).not.toHaveBeenCalled();
    expect(screen.getByText("The camera is off")).toBeTruthy();
    expect(screen.getByText("AutoPrint uses the camera only to read the QR code on a shop's sign.")).toBeTruthy();
    expect(screen.queryByTestId("camera")).toBeNull();
    expect(screen.queryByRole("button", { name: "Allow the camera" })).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Open settings" }));
    expect(openSettings).toHaveBeenCalledTimes(1);
    await fireEvent.press(screen.getByRole("button", { name: "Type the code instead" }));
    expect(router.replace).toHaveBeenCalledWith("/");
  });

  it("refused once before: does not ask by itself, offers to ask, and goes back when there is a screen behind", async () => {
    mockCamera.permission = permission(false, "denied", true);
    router.canGoBack.mockReturnValue(true);
    await render(<Scan />);
    expect(mockCamera.request).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Open settings" })).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Allow the camera" }));
    expect(mockCamera.request).toHaveBeenCalledTimes(1);
    await fireEvent.press(screen.getByRole("button", { name: "Type the code instead" }));
    expect(router.back).toHaveBeenCalledTimes(1);
  });

  it("the system's question dismissed without an answer counts as refused", async () => {
    mockCamera.permission = permission(false, "undetermined", true);
    mockCamera.request = jest.fn(async () => permission(false, "undetermined", true));
    await render(<Scan />);
    expect(await screen.findByText("The camera is off")).toBeTruthy();
  });
});

describe("scan: reading a sign", () => {
  it("looks for QR codes only", async () => {
    await render(<Scan />);
    expect(screen.getByTestId("camera")).toBeTruthy();
    expect(mockCamera.props?.barcodeScannerSettings).toEqual({ barcodeTypes: ["qr"] });
    expect(screen.getByText("Point the camera at the QR code on the shop's sign.")).toBeTruthy();
    expect(mockCamera.request).not.toHaveBeenCalled();
  });

  it("a shop sign opens the shop once, however many times the camera reports it", async () => {
    await render(<Scan />);
    await scan("https://autoprint-v4.vercel.app/s/tst001");
    await scan("https://autoprint-v4.vercel.app/s/tst001");
    await scan("https://autoprint-v4.vercel.app/s/ABC123");
    expect(router.replace).toHaveBeenCalledTimes(1);
    expect(router.replace).toHaveBeenCalledWith("/s/TST001");
    expect(haptics.notificationAsync).toHaveBeenCalledTimes(1);
    expect(haptics.notificationAsync).toHaveBeenCalledWith("success");
  });

  it("anything else gets one calm line, then scanning carries on", async () => {
    jest.useFakeTimers();
    await render(<Scan />);
    await scan("upi://pay?pa=shop@upi&pn=Shop");
    await scan("upi://pay?pa=shop@upi&pn=Shop");
    expect(screen.getByText("That is not an AutoPrint shop sign.")).toBeTruthy();
    expect(haptics.notificationAsync).toHaveBeenCalledTimes(1);          // one refusal for one wrong code, not one a frame
    expect(haptics.notificationAsync).toHaveBeenCalledWith("warning");
    expect(router.replace).not.toHaveBeenCalled();
    await act(async () => { jest.advanceTimersByTime(4100); });
    expect(screen.queryByText("That is not an AutoPrint shop sign.")).toBeNull();
    await scan("autoprint://s/TST001");
    expect(router.replace).toHaveBeenCalledWith("/s/TST001");
  });

  it("the light switch turns the torch on and off", async () => {
    await render(<Scan />);
    expect(mockCamera.props?.enableTorch).toBe(false);
    await fireEvent.press(screen.getByRole("switch", { name: "Light" }));
    expect(mockCamera.props?.enableTorch).toBe(true);
    expect(screen.getByRole("switch", { name: "Light" }).props.accessibilityState).toMatchObject({ checked: true });
    await fireEvent.press(screen.getByRole("switch", { name: "Light" }));
    expect(mockCamera.props?.enableTorch).toBe(false);
  });
});
