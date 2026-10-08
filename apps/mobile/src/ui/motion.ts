// Motion helpers. Everything here runs on the UI thread (Reanimated), moves only transform and opacity,
// lasts 140 to 280 ms, and does nothing when the phone asks for reduced motion.
import { useEffect } from "react";
import { Platform } from "react-native";
import * as Haptics from "expo-haptics";
import { Easing, useAnimatedStyle, useReducedMotion, useSharedValue, withDelay, withTiming } from "react-native-reanimated";
import { motion } from "../theme";

export { useReducedMotion };

/** The one easing of the app (the website's cubic-bezier). */
export const ease = Easing.bezier(motion.easing[0], motion.easing[1], motion.easing[2], motion.easing[3]);

/** `withTiming` with the app's easing. `ms` is one of motion.fast, motion.base, motion.slow. */
export const timing = (ms: number = motion.base) => ({ duration: ms, easing: ease });

/**
 * A small touch on the fingers. "light" for a press, "success" when something finished, "warning" when it did not.
 * Never throws; does nothing on web.
 */
export function haptic(kind: "light" | "success" | "warning" = "light"): void {
  if (Platform.OS === "web") return;
  try {
    const done = kind === "light"
      ? Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light)
      : Haptics.notificationAsync(kind === "success" ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning);
    void done.catch(() => undefined);
  } catch { /* a phone without a motor */ }
}

/**
 * Press feedback: the element shrinks to 0.97 the moment a finger lands and returns when it lifts.
 * Spread `handlers` on a Pressable and put `style` on an Animated.View around (or as) its content.
 * `PressableScale` already does this; use the hook only for something it cannot wrap.
 */
export function usePressScale(to = 0.97) {
  const reduced = useReducedMotion();
  const pressed = useSharedValue(0);
  const style = useAnimatedStyle(() => ({ transform: [{ scale: 1 - (1 - to) * pressed.value }] }));
  return {
    style,
    handlers: {
      onPressIn: () => { pressed.value = reduced ? 0 : withTiming(1, { duration: 80, easing: ease }); },
      onPressOut: () => { pressed.value = withTiming(0, timing(motion.fast)); },
    },
  };
}

/**
 * Something that has just arrived rises 8 dp and fades in over 280 ms. Put the returned style on an Animated.View.
 * `delay` (ms) staggers a short list; keep it under 200. `FadeInUp` is the component form.
 */
export function useFadeInUp(delay = 0) {
  const reduced = useReducedMotion();
  const shown = useSharedValue(reduced ? 1 : 0);
  useEffect(() => {
    if (!reduced) shown.value = withDelay(delay, withTiming(1, timing(motion.base)));
  }, [delay, reduced, shown]);
  return useAnimatedStyle(() => ({ opacity: shown.value, transform: [{ translateY: (1 - shown.value) * 8 }] }));
}
