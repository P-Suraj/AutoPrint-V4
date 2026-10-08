// PLACEHOLDER. Order: pay, live status, the code to say at the counter, cancel. Replace this whole file.
import { useLocalSearchParams } from "expo-router";
import { Card, Screen, StatusTrack, Text, TopBar } from "../../src/ui";

export default function Order() {
  const { orderId } = useLocalSearchParams<{ orderId: string }>();
  return (
    <Screen topBar={<TopBar back title="Your order" />}>
      <Card>
        <Text variant="eyebrow">Order</Text>
        <Text variant="meta" selectable>{orderId}</Text>
        <StatusTrack done={1} />
        <Text>Payment, the live status of each file, the order code and Cancel will be here.</Text>
      </Card>
    </Screen>
  );
}
