import type { ReactNode } from "react";
import { Pressable, type AccessibilityRole, type AccessibilityState, type GestureResponderEvent, type StyleProp, type ViewStyle } from "react-native";
import Animated from "react-native-reanimated";
import { haptic, usePressScale } from "./motion";

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

export type PressableScaleProps = {
  onPress?: (e: GestureResponderEvent) => void;
  /** Read by the screen reader. Required: every control says what it does. */
  accessibilityLabel: string;
  accessibilityRole?: AccessibilityRole;
  accessibilityState?: AccessibilityState;
  accessibilityHint?: string;
  disabled?: boolean;
  /** Set false for a control that should stay silent on the fingers. */
  haptics?: boolean;
  /** Extra touch area around a small control, in dp on every side. */
  hitSlop?: number;
  style?: StyleProp<ViewStyle>;
  children?: ReactNode;
  testID?: string;
};

/**
 * The base of everything that can be pressed: it answers at once (scale to 0.97 and a light haptic).
 * Use it for a row, a card or an icon button. For a normal button use `Button`.
 */
export function PressableScale({ onPress, disabled, haptics = true, accessibilityRole = "button", accessibilityState, style, children, ...rest }: PressableScaleProps) {
  const press = usePressScale();
  return (
    <AnimatedPressable
      {...rest}
      accessibilityRole={accessibilityRole}
      accessibilityState={{ disabled: !!disabled, ...accessibilityState }}
      disabled={disabled}
      onPressIn={() => { press.handlers.onPressIn(); if (haptics) haptic("light"); }}
      onPressOut={press.handlers.onPressOut}
      onPress={onPress}
      style={[style, press.style]}
    >
      {children}
    </AnimatedPressable>
  );
}
