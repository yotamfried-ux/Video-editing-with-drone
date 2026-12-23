import { Redirect } from 'expo-router';

/** A visitor usually arrives from a shared link and can watch and buy without an account, so the clips come first. */
export default function Index() {
  return <Redirect href="/(tabs)/discover" />;
}
