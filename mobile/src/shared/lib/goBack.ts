import type { Router } from 'expo-router';

/** Back, or the clips when this page was opened directly from a link and there is nothing to go back to. */
export function goBack(router: Router, fallback: '/(tabs)/discover' | '/(tabs)/profile' | '/(auth)/login' = '/(tabs)/discover'): void {
  if (router.canGoBack()) router.back();
  else router.replace(fallback);
}
