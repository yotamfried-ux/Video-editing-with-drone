import React, { useState } from 'react';
import { View, StyleSheet, Pressable, useWindowDimensions } from 'react-native';
import { ActivityIndicator, Switch } from 'react-native-paper';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { EmptyState } from '@/shared/components/EmptyState';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { ScreenHeader } from '@/shared/components/ScreenHeader';
import { ProtectedPlayer } from '@/features/video/components/ProtectedPlayer';
import { useReelStream } from '@/features/video/hooks/useReelStream';
import { previewExplanation, previewLabel } from '@/features/reel/previewInfo';
import { useReelOwnership } from '@/features/reel/useReelOwnership';
import { isSafeCheckoutUrl } from '@/features/payment/lib/checkout';
import { openDownloadUrl } from '@/shared/lib/browserActions';
import { formatIls } from '@/features/payment/lib/checkout';
import { goBack as leave } from '@/shared/lib/goBack';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing, WIDE_BREAKPOINT } from '@/shared/constants/theme';

export default function ReelScreen() {
  const { token } = useLocalSearchParams<{ token: string }>();
  const router = useRouter();
  const { data, loading, error } = useReelStream(token);
  const { ownership, status: ownershipStatus, ownershipError, refresh: refreshOwnership, busy, error: followError, setFollowing } = useReelOwnership(token);
  const [ended, setEnded] = useState(false);
  // Keep the controls clear of a phone's notch and home bar.
  const insets = useSafeAreaInsets();
  const wide = useWindowDimensions().width >= WIDE_BREAKPOINT;
  const goBack = () => leave(router);

  if (loading) {
    return (
      <SafeArea>
        <ScreenHeader onBack={goBack} />
        <View style={styles.center}>
          <ActivityIndicator animating color={Colors.accent} />
          <Text variant="body" color={Colors.textSecondary}>Loading the preview…</Text>
        </View>
      </SafeArea>
    );
  }

  if (error || !data) {
    return (
      <SafeArea>
        <View style={styles.center}>
          <EmptyState
            icon={error?.includes('410') ? 'clock-alert-outline' : 'video-off-outline'}
            title={error?.includes('410') ? 'This clip has expired' : 'Clip unavailable'}
            body={error?.includes('410')
              ? 'Clips stay on sale for a limited time after the session.'
              : 'It may have been removed, or the connection dropped.'}
            actionLabel="Go Back"
            onAction={goBack}
          />
        </View>
      </SafeArea>
    );
  }

  const purchased = Boolean(ownership?.purchased);
  const soldToSomeoneElse = Boolean(data.sold) && !purchased;

  return (
    <View style={[styles.fullscreen, wide && styles.wide]}>
      <View style={styles.stage}>
        <ProtectedPlayer
          streamUrl={data.streamUrl}
          watermarkSuffix={data.watermarkSuffix}
          onEnd={() => setEnded(true)}
        />

      <Pressable
        testID="reel-back"
        style={[styles.back, { top: insets.top + Spacing.sm }]}
        onPress={goBack}
        accessibilityRole="button"
        accessibilityLabel="Back"
        hitSlop={8}
        {...ui('press')}
      >
        <MaterialCommunityIcons name="arrow-left" size={24} color={Colors.textPrimary} />
      </Pressable>

      {/* What the customer is looking at: a preview, and how much of the clip it is. */}
      <View style={[styles.previewChip, { top: insets.top + Spacing.sm + 6 }]} pointerEvents="none">
        <MaterialCommunityIcons name="eye-outline" size={14} color={Colors.textPrimary} />
        <Text testID="reel-preview-label" variant="caption" color={Colors.textPrimary}>
          {previewLabel(data.previewSeconds, data.fullSeconds)}
        </Text>
      </View>
      </View>

      <View style={[styles.panel, wide && styles.panelWide, { paddingBottom: insets.bottom + Spacing.lg }]} {...ui('enter')}>
        {purchased ? (
          <>
            <View style={styles.ownedRow}>
              <MaterialCommunityIcons name="check-decagram" size={22} color={Colors.success} />
              <Text testID="reel-owned" variant="title">You own this clip</Text>
            </View>
            <Text variant="caption" color={Colors.textSecondary}>
              Above is the preview. Your download is the full clip in full quality, without the watermark.
            </Text>
            <Button
              testID="reel-download"
              icon="download"
              label={ownership?.download_url ? 'Download full clip' : 'Preparing your clip…'}
              disabled={!isSafeCheckoutUrl(ownership?.download_url)}
              onPress={() => {
                if (ownership?.download_url && isSafeCheckoutUrl(ownership.download_url)) {
                  void openDownloadUrl(ownership.download_url);
                }
              }}
            />
            {ownership?.can_follow && (
              <View style={styles.followRow}>
                <View style={{ flex: 1 }}>
                  <Text variant="body">Tell me about more clips of this athlete</Text>
                  <Text variant="caption" color={Colors.textSecondary}>
                    We will e-mail you when a new clip of them is ready.
                  </Text>
                </View>
                <Switch
                  testID="reel-follow-switch"
                  value={Boolean(ownership.following)}
                  disabled={busy}
                  onValueChange={(next) => setFollowing(next)}
                />
              </View>
            )}
            {followError && <Text variant="caption" color={Colors.danger}>{followError}</Text>}
          </>
        ) : ownershipStatus === 'network_error' ? (
          <>
            <Text testID="reel-ownership-error" variant="caption" color={Colors.danger}>
              {ownershipError ?? 'Could not verify your purchase status. Check your connection and retry.'}
            </Text>
            <Button
              testID="reel-ownership-retry"
              icon="refresh"
              label="Retry purchase check"
              variant="secondary"
              onPress={() => { void refreshOwnership(); }}
            />
          </>
        ) : (
          <>
            <Text testID="reel-preview-explanation" variant="caption" color={Colors.textPrimary}>
              {ended ? 'The preview has ended. ' : ''}
              {previewExplanation(data.fullSeconds)}
            </Text>
            {soldToSomeoneElse ? (
              <Text testID="reel-sold" variant="title" color={Colors.textSecondary}>This clip was already sold</Text>
            ) : (
              <>
                {data.priceIls ? (
                  <View style={styles.priceRow}>
                    <Text testID="reel-price" variant="display">{formatIls(data.priceIls)}</Text>
                    <Text variant="caption" color={Colors.textSecondary}>One-time payment</Text>
                  </View>
                ) : null}
                <Button
                testID="reel-buy"
                icon="lock-open-variant-outline"
                label={ownershipStatus === 'unknown_loading' ? 'Checking ownership…' : 'Buy the full clip'}
                disabled={ownershipStatus === 'unknown_loading'}
                onPress={() => router.push(`/checkout/${token}`)}
                />
              </>
            )}
          </>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  fullscreen: { flex: 1, backgroundColor: '#000' },
  wide: { flexDirection: 'row' },
  stage: { flex: 1 },
  priceRow: { flexDirection: 'row', alignItems: 'baseline', gap: Spacing.sm },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: Spacing.sm },
  back: {
    position: 'absolute', left: Spacing.md,
    width: 44, height: 44, alignItems: 'center', justifyContent: 'center',
    backgroundColor: 'rgba(0,0,0,0.5)', borderRadius: 22,
  },
  ownedRow: { flexDirection: 'row', alignItems: 'center', gap: Spacing.sm },
  previewChip: {
    position: 'absolute', right: Spacing.md,
    flexDirection: 'row', alignItems: 'center', gap: 6,
    paddingHorizontal: Spacing.sm, paddingVertical: 6,
    backgroundColor: 'rgba(0,0,0,0.65)', borderRadius: 14,
  },
  panel: {
    padding: Spacing.lg, gap: Spacing.sm,
    backgroundColor: Colors.background,
  },
  panelWide: {
    width: 380, justifyContent: 'center', gap: Spacing.md,
    borderLeftWidth: 1, borderLeftColor: Colors.cardBorder,
  },
  followRow: { flexDirection: 'row', alignItems: 'center', gap: Spacing.md, marginTop: Spacing.xs },
});
