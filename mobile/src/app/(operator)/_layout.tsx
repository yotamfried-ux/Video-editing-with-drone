import { Redirect, Stack } from 'expo-router';
import { useOperatorUnlock } from '@/features/operator/hooks/useOperatorUnlock';

export default function OperatorLayout() {
  const unlocked = useOperatorUnlock((s) => s.unlocked);
  if (!unlocked) return <Redirect href="/(tabs)/profile" />;
  return <Stack screenOptions={{ headerShown: false }} />;
}
