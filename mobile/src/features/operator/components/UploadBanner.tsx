import React from 'react';
import { StyleSheet, View } from 'react-native';
import { Text } from '@/shared/components/Text';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';
import { isUploading, summarizeUploads, useUploads } from '../lib/uploadStore';

/** On every operator screen while videos upload. */
export function UploadBanner() {
  const items = useUploads((state) => state.items);
  const bytesPerSecond = useUploads((state) => state.bytesPerSecond);
  if (!isUploading(items)) return null;
  const { done, total, percent, speed, timeLeft } = summarizeUploads(items, bytesPerSecond);
  return (
    <View testID="upload-banner" style={styles.banner}>
      <Text variant="caption" color={Colors.textPrimary}>
        {[`Uploading videos: ${done} of ${total} done`, `${percent}%`, speed, timeLeft].filter(Boolean).join(' · ')}
      </Text>
      <View style={styles.track}><View style={[styles.fill, { width: `${percent}%` }]} /></View>
    </View>
  );
}

const styles = StyleSheet.create({
  banner: { gap: Spacing.xs, padding: Spacing.sm, borderRadius: Radius.md, backgroundColor: Colors.card },
  track: { height: 4, borderRadius: Radius.full, overflow: 'hidden', backgroundColor: Colors.cardBorder },
  fill: { height: 4, backgroundColor: Colors.accent },
});
