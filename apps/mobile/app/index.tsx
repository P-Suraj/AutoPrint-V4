// PLACEHOLDER. Home: enter or scan a shop code, recent shops, my orders. Replace this whole file.
import { router } from "expo-router";
import { Button, Card, Screen, Text, TopBar } from "../src/ui";

export default function Home() {
  return (
    <Screen topBar={<TopBar />}>
      <Text variant="title">Print at a shop near you</Text>
      <Card>
        <Text variant="eyebrow">Home</Text>
        <Text>The shop code box, the scan button, recent shops and my orders will be here.</Text>
        <Button label="Open a test shop" icon="arrow-right" onPress={() => router.push("/s/TST001")} />
        <Button label="Scan a shop sign" icon="camera" onPress={() => router.push("/scan")} />
      </Card>
      <Button variant="link" label="Design gallery" onPress={() => router.push("/gallery")} />
    </Screen>
  );
}
