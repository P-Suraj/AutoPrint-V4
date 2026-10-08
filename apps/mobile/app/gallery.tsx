// Every building block in every state, in one place, light and dark. For checking the look only:
// this screen and the link to it on the home screen are removed before release.
import { useState, type ReactNode } from "react";
import { View } from "react-native";
import { useLocalSearchParams } from "expo-router";
import { ThemeProvider, palettes, space, useTheme, type Scheme } from "../src/theme";
import {
  Button, Card, FadeInUp, Field, Icon, Money, Note, PressableScale, Screen, Segmented, Skeleton, StatusTrack, Stepper, Text, TopBar,
  haptic,
} from "../src/ui";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card>
      <Text variant="eyebrow">{title}</Text>
      {children}
    </Card>
  );
}

function Swatches() {
  const { colors } = useTheme();
  const names = ["bg", "card", "ink", "muted", "line", "brand", "brandSoft", "ok", "warn", "err"] as const;
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.sm }}>
      {names.map((n) => (
        <View key={n} style={{ alignItems: "center", gap: 4, width: 56 }}>
          <View style={{ width: 40, height: 40, borderRadius: 10, backgroundColor: colors[n], borderWidth: 1, borderColor: colors.line }} />
          <Text variant="meta" style={{ fontSize: 11 }} numberOfLines={1}>{n}</Text>
        </View>
      ))}
    </View>
  );
}

export default function Gallery() {
  const system = useTheme().scheme;
  const asked = useLocalSearchParams<{ scheme?: string }>().scheme;
  const [scheme, setScheme] = useState<Scheme>(asked === "dark" || asked === "light" ? asked : system);
  const [copies, setCopies] = useState(2);
  const [colour, setColour] = useState<"bw" | "colour">("bw");
  const [sides, setSides] = useState<"one" | "both" | "booklet">("one");
  const [code, setCode] = useState("TST001");
  const [done, setDone] = useState(1);
  const [loading, setLoading] = useState(false);
  const [round, setRound] = useState(0);

  return (
    <ThemeProvider scheme={scheme}>
      <Screen
        topBar={<TopBar back title="Design gallery" right={<Icon name={scheme === "dark" ? "moon" : "sun"} tone="muted" />} />}
        footer={<Button variant="primary" size="lg" fullWidth label="Footer: the main action" onPress={() => haptic("success")} />}
      >
        <Segmented label="Theme" value={scheme} onChange={setScheme} options={[{ value: "light", label: "Light" }, { value: "dark", label: "Dark" }]} />

        <Section title="Text">
          <Text variant="title">Title: one per screen</Text>
          <Text variant="heading">Heading: a card or section</Text>
          <Text>Body: plain short sentences. Sent to printer, never printed.</Text>
          <Text variant="meta">Meta: secondary detail, 12 pages, black and white</Text>
          <Text variant="eyebrow">Eyebrow</Text>
          <Text variant="code">K7QD</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.md }}>
            {(["brand", "ok", "warn", "err"] as const).map((t) => <Text key={t} tone={t} strong>{t}</Text>)}
          </View>
          <View style={{ flexDirection: "row", alignItems: "baseline", gap: space.md }}>
            <Money paise={600} variant="title" />
            <Money paise={1250} variant="heading" />
            <Money paise={30000000} tone="muted" />
          </View>
        </Section>

        <Section title="Colours">
          <Swatches />
          <Text variant="meta">{`Background ${palettes[scheme].bg}, accent ${palettes[scheme].brand}`}</Text>
        </Section>

        <Section title="Buttons">
          <Button variant="primary" fullWidth size="lg" label="Send to shop" onPress={() => { setLoading(true); setTimeout(() => setLoading(false), 1500); }} loading={loading} />
          <Button variant="primary" fullWidth label="Primary, loading" loading />
          <Button variant="primary" fullWidth label="Primary, disabled" disabled />
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.sm }}>
            <Button label="Quiet" />
            <Button label="With icon" icon="file-plus" />
            <Button variant="danger" label="Cancel order" />
            <Button label="Disabled" disabled />
            <Button variant="link" label="Link" />
          </View>
          <PressableScale accessibilityLabel="A pressable row" onPress={() => haptic("light")}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: space.md, minHeight: 48 }}>
              <Icon name="map-pin" tone="brand" />
              <View style={{ flex: 1 }}>
                <Text strong>PressableScale: a row</Text>
                <Text variant="meta">TST001</Text>
              </View>
              <Icon name="chevron-right" tone="muted" />
            </View>
          </PressableScale>
        </Section>

        <Section title="Notes">
          <Note>The shop's computer is on. Your files go straight to it.</Note>
          <Note tone="warn" title="The shop is closed">You can still send. It will print when the shop opens.</Note>
          <Note tone="error">Could not reach AutoPrint. Check your connection and try again.</Note>
        </Section>

        <Section title="Fields">
          <Field label="Shop code" hint="Three letters and three digits, on the shop's sign" variant="code" value={code} onChangeText={setCode} maxLength={8} placeholder="ABC123" />
          <Field label="Pages" hint="For example 1-3, 5" placeholder="All pages" />
          <Field label="Pages" value="9-2" error="Use page numbers from 1 to 12, like 1-3, 5." />
        </Section>

        <Section title="Stepper and Segmented">
          <Stepper label="Copies" value={copies} onChange={setCopies} />
          <Stepper label="Copies, disabled" value={1} onChange={() => undefined} disabled />
          <Segmented label="Colour" value={colour} onChange={setColour}
            options={[{ value: "bw", label: "Black and white", hint: "₹2 a side" }, { value: "colour", label: "Colour", hint: "₹10 a side" }]} />
          <Segmented label="Sides" value={sides} onChange={setSides}
            options={[{ value: "one", label: "One" }, { value: "both", label: "Both" }, { value: "booklet", label: "Booklet" }]} />
          <Segmented label="Colour, disabled" value="bw" onChange={() => undefined} disabled
            options={[{ value: "bw", label: "Black and white" }, { value: "colour", label: "Colour", hint: "Not at this shop" }]} />
        </Section>

        <Section title="Status track">
          <StatusTrack done={done} />
          <View style={{ flexDirection: "row", gap: space.sm }}>
            <Button label="Next step" onPress={() => { setDone((d) => Math.min(4, d + 1)); haptic("success"); }} />
            <Button variant="link" label="Start again" onPress={() => setDone(0)} />
          </View>
          {[0, 2, 4].map((n) => <StatusTrack key={n} done={n} />)}
        </Section>

        <Section title="Skeleton and arriving">
          <Skeleton width="55%" height={22} />
          <Skeleton />
          <Skeleton width="80%" />
          <Skeleton height={72} radius={16} />
          <FadeInUp key={round}><Note>FadeInUp: this rose 8 dp and faded in.</Note></FadeInUp>
          <Button label="Play again" onPress={() => setRound((r) => r + 1)} />
        </Section>
      </Screen>
    </ThemeProvider>
  );
}
