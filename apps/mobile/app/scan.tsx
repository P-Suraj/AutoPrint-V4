// PLACEHOLDER. Scan a shop sign with the camera (expo-camera), then open /s/{code}. Replace this whole file.
import { Card, Screen, Text, TopBar } from "../src/ui";

export default function Scan() {
  return (
    <Screen topBar={<TopBar back title="Scan a shop sign" />}>
      <Card>
        <Text variant="eyebrow">Scan</Text>
        <Text>The camera view will be here. The camera is asked for only on this screen.</Text>
      </Card>
    </Screen>
  );
}
