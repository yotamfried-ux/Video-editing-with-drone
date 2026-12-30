import React from 'react';
import { Pressable, View, StyleSheet } from 'react-native';
import { useRouter } from 'expo-router';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Badge } from '@/shared/components/Badge';
import { ui } from '@/shared/lib/ui';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';
import { ReelPoster } from './ReelPoster';
import type { ReelItem } from '../hooks/useSessions';

type IconName = React.ComponentProps<typeof MaterialCommunityIcons>['name'];

const SPORT_ICON: Record<string, IconName> = {
  surfing: 'surfing',
  football: 'soccer',
  basketball: 'basketball',
  skateboarding: 'skateboarding',
  skiing: 'ski',
  snowboarding: 'snowboard',
  cycling: 'bike',
  mtb: 'bike-fast',
  default: 'movie-open-outline',
};

const STATE_LABEL = { live: 'on sale', sold: 'sold', expired: 'expired' } as const;

interface Props {
  reel: ReelItem;
  /** Card width in points; the grid decides how many fit. */
  width: number;
}

export function ReelThumb({ reel, width }: Props) {
  const router = useRouter();
  const icon = SPORT_ICON[reel.sport] ?? SPORT_ICON.default;
  const isExpired = new Date(reel.expires_at) < new Date();
  const isSold = reel.status === 'sold';
  const badgeType = isSold ? 'sold' : isExpired ? 'expired' : 'live';

  return (
    <Pressable
      testID={`reel-thumb-${reel.id}-${badgeType}`}
      style={[styles.thumb, { width }]}
      onPress={() => router.push(`/reel/${reel.token}`)}
      accessibilityRole="button"
      accessibilityLabel={`${reel.sport || 'Sport'} clip, ${STATE_LABEL[badgeType]}`}
      {...ui('press', 'clip')}
    >
      <View style={styles.placeholder}>
        <MaterialCommunityIcons name={icon} size={44} color={Colors.textSecondary} />
      </View>
      {reel.preview_url ? <ReelPoster uri={reel.preview_url} /> : null}
      {isSold || isExpired ? <View style={styles.dim} pointerEvents="none" /> : (
        <View style={styles.playWrap} pointerEvents="none">
          <View style={styles.play}>
            <MaterialCommunityIcons name="play" size={24} color={Colors.background} />
          </View>
        </View>
      )}
      <View style={styles.overlay}>
        <Badge
          type={badgeType}
          expiresAt={!isSold && !isExpired ? reel.expires_at : undefined}
        />
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  thumb: {
    aspectRatio: 9 / 16,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.cardBorder,
    backgroundColor: Colors.card,
    overflow: 'hidden',
  },
  placeholder: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: Colors.card,
  },
  playWrap: { position: 'absolute', right: Spacing.sm, bottom: Spacing.sm },
  dim: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(10,14,26,0.6)' },
  play: {
    width: 40, height: 40, borderRadius: 20, alignItems: 'center', justifyContent: 'center',
    backgroundColor: Colors.accent,
  },
  overlay: {
    position: 'absolute',
    top: Spacing.sm,
    left: Spacing.sm,
  },
});
