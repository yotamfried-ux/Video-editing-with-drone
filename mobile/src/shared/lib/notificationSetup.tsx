import { useEffect } from 'react';
import { Platform } from 'react-native';
import { useRouter } from 'expo-router';
import * as Notifications from 'expo-notifications';
import { registerPushToken } from './notifications';
import { authedFetch } from './authedFetch';

export async function syncPushToken(userId: string): Promise<void> {
  void userId;
  const token = await registerPushToken();
  if (!token) return;
  await authedFetch<{ data: unknown }>('/api/push-token', {
    method: 'POST',
    body: JSON.stringify({ token, platform: Platform.OS }),
  });
}

export function NotificationLinks() {
  const router = useRouter();
  useEffect(() => {
    const open = (response: Notifications.NotificationResponse | null) => {
      const data = response?.notification.request.content.data as { screen?: string; token?: string } | undefined;
      if (data?.screen === 'reel' && typeof data.token === 'string' && /^[A-Za-z0-9_-]{8,80}$/.test(data.token)) {
        router.push(`/reel/${data.token}`);
      }
    };
    Notifications.getLastNotificationResponseAsync().then(open).catch(() => {});
    const sub = Notifications.addNotificationResponseReceivedListener(open);
    return () => sub.remove();
  }, [router]);
  return null;
}
