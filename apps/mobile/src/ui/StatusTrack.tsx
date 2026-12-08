import { useEffect } from "react";
import { StyleSheet, View } from "react-native";
import Animated, { cancelAnimation, useAnimatedStyle, useSharedValue, withRepeat, withTiming } from "react-native-reanimated";
import type { Schemas } from "../api";
import { motion, useTheme } from "../theme";
import { ease, timing, useReducedMotion } from "./motion";
import { Icon } from "./Icon";
import { Text } from "./Text";

type JobStatus = Schemas["OrderJobView"]["status"];

/** The four steps of a print that goes well. The words are the website's. */
export const TRACK_STEPS = ["Sent", "Approved", "Printer", "Collect"] as const;

// How many steps are behind a job. Other states (declined, cancelled, a problem) have no place on the track.
const STEPS_DONE: Partial<Record<JobStatus, number>> = { awaiting_approval: 1, approved: 2, printing: 2, completed: 4 };

/** Steps finished for a job's status, or null when the track should not be shown at all (the website's rule). */
export function stepsDone(status: JobStatus): number | null {
  return STEPS_DONE[status] ?? null;
}

const DOT = 20;
const LINE = 3;

export type StatusTrackProps = {
  /** How many of the four steps are finished, 0 to 4. The next one is the active step. Use `stepsDone(job.status)`. */
  done: number;
};

/** The four-step line of the order screen. A finished step fills green; the active step pulses gently. */
export function StatusTrack({ done }: StatusTrackProps) {
  const now = TRACK_STEPS[done];
  const label = done >= TRACK_STEPS.length ? "All steps done. Ready to collect."
    : done === 0 ? `Next step: ${now}` : `Done: ${TRACK_STEPS.slice(0, done).join(", ")}. Next: ${now}`;
  return (
    <View style={styles.track} accessible accessibilityRole="progressbar" accessibilityLabel={label}
      accessibilityValue={{ min: 0, max: TRACK_STEPS.length, now: Math.min(done, TRACK_STEPS.length) }}>
      {TRACK_STEPS.map((step, i) => (
        // the line to the next step: full when that step is done, half when it is the active one
        <Step key={step} label={step} state={stateOf(i, done)} last={i === TRACK_STEPS.length - 1}
          reach={stateOf(i + 1, done) === "done" ? 1 : stateOf(i + 1, done) === "now" ? 0.5 : 0} />
      ))}
    </View>
  );
}

type StepState = "done" | "now" | "todo";
const stateOf = (i: number, done: number): StepState => (i < done ? "done" : i === done ? "now" : "todo");

function Step({ label, state, reach, last }: { label: string; state: StepState; reach: number; last: boolean }) {
  const { colors: c } = useTheme();
  const reduced = useReducedMotion();
  const fill = useSharedValue(reach);
  const pop = useSharedValue(1);
  const ping = useSharedValue(0);
  useEffect(() => {
    fill.value = reduced ? reach : withTiming(reach, timing(motion.slow));
  }, [reach, reduced, fill]);
  useEffect(() => {
    if (state !== "done" || reduced) return;
    pop.value = 0.85;
    pop.value = withTiming(1, timing(motion.base));
  }, [state, reduced, pop]);
  useEffect(() => {
    if (state !== "now" || reduced) { ping.value = 0; return; }
    ping.value = withRepeat(withTiming(1, { duration: 2200, easing: ease }), -1, false);
    return () => cancelAnimation(ping);
  }, [state, reduced, ping]);
  const lineStyle = useAnimatedStyle(() => ({ transform: [{ scaleX: fill.value }] }));
  const popStyle = useAnimatedStyle(() => ({ transform: [{ scale: pop.value }] }));
  const pingStyle = useAnimatedStyle(() => ({ opacity: 0.35 * (1 - ping.value), transform: [{ scale: 1 + 1.4 * ping.value }] }));
  const dot = state === "done" ? { backgroundColor: c.ok, borderColor: c.ok }
    : state === "now" ? { backgroundColor: c.card, borderColor: c.brand }
    : { backgroundColor: c.card, borderColor: c.line };
  return (
    <View style={styles.step}>
      {last ? null : (
        <View style={[styles.line, { backgroundColor: c.line }]}>
          <Animated.View style={[styles.lineFill, { backgroundColor: c.ok }, lineStyle]} />
        </View>
      )}
      {state === "now" ? <Animated.View style={[styles.ping, { backgroundColor: c.brand }, pingStyle]} /> : null}
      <Animated.View style={[styles.dot, dot, popStyle]}>
        {state === "done" ? <Icon name="check" size={12} color="#ffffff" /> : null}
      </Animated.View>
      <Text variant="meta" strong tone={state === "todo" ? "muted" : "ink"} align="center" numberOfLines={1} style={styles.label}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  track: { flexDirection: "row", alignSelf: "stretch" },
  step: { flex: 1, alignItems: "center", gap: 6 },
  // runs from the middle of this step to the middle of the next one, behind both dots (the next step is drawn later, so on top)
  line: { position: "absolute", top: (DOT - LINE) / 2, left: "50%", width: "100%", height: LINE },
  lineFill: { flex: 1, transformOrigin: "left" },
  ping: { position: "absolute", top: 0, width: DOT, height: DOT, borderRadius: DOT / 2 },
  dot: { width: DOT, height: DOT, borderRadius: DOT / 2, borderWidth: 3, alignItems: "center", justifyContent: "center" },
  label: { fontSize: 13, lineHeight: 17 },
});
