import React from 'react';
import {
  FlatList,
  View,
  StyleSheet,
  RefreshControl,
  useWindowDimensions,
} from 'react-native';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { EmptyState } from '@/shared/components/EmptyState';
import { Skeleton } from '@/shared/components/Skeleton';
import { SessionCard } from '@/features/sessions/components/SessionCard';
import { ReelThumb } from '@/features/sessions/components/ReelThumb';
import { useSessions } from '@/features/sessions/hooks/useSessions';
import { GRID_GAP, gridCardWidth } from '@/features/sessions/hooks/cardGrid';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing } from '@/shared/constants/theme';

export default function DiscoverScreen() {
  const { sessions, loading, error, refresh, loadMore, hasMore } = useSessions();
  const { width: windowWidth } = useWindowDimensions();
  const cardWidth = gridCardWidth(windowWidth);

  return (
    <SafeArea width="grid" tab>
      <View style={styles.header}>
        <Text variant="display">SportReel</Text>
        <Text variant="caption" color={Colors.textSecondary}>
          Your clips from the water, ready to watch
        </Text>
      </View>
      <FlatList
        data={sessions}
        keyExtractor={(s) => `${s.recording_date}__${s.sport}`}
        refreshControl={
          <RefreshControl
            refreshing={loading}
            onRefresh={refresh}
            tintColor={Colors.accent}
          />
        }
        onEndReached={() => hasMore && loadMore()}
        onEndReachedThreshold={0.3}
        contentContainerStyle={styles.list}
        renderItem={({ item: session, index }) => (
          // Only the first day arrives with motion: the others are mounted while scrolling.
          <View {...ui(index === 0 && 'enter')}>
            <SessionCard
              recording_date={session.recording_date}
              sport={session.sport}
              reelCount={session.reels.length}
            />
            <View style={styles.grid} {...ui(index === 0 && 'stagger')}>
              {session.reels.map((reel) => (
                <ReelThumb key={reel.id} reel={reel} width={cardWidth} />
              ))}
            </View>
          </View>
        )}
        ListFooterComponent={
          // A later page that failed must not look like the end of the list.
          error && sessions.length > 0 ? (
            <View style={styles.footer}>
              <Text variant="caption" color={Colors.textSecondary}>Could not load more clips.</Text>
              <Button label="Try Again" variant="secondary" onPress={loadMore} />
            </View>
          ) : null
        }
        ListEmptyComponent={
          loading ? (
            // The shape of what is coming, so the screen does not jump when it arrives.
            <View testID="discover-loading">
              <Skeleton style={styles.skeletonTitle} />
              <View style={styles.grid}>
                {[0, 1, 2, 3].map((i) => <Skeleton key={i} style={[styles.skeletonThumb, { width: cardWidth }]} />)}
              </View>
            </View>
          ) : error ? (
            // A failed request is not "no sessions": say so and offer a retry.
            <EmptyState
              testID="discover-error"
              icon="wifi-off"
              title="Could not load sessions"
              body="Check your connection and try again."
              actionLabel="Try Again"
              actionTestID="discover-retry"
              onAction={refresh}
            />
          ) : (
            <EmptyState
              icon="video-outline"
              title="No sessions yet"
              body="Clips appear here after a filmed session."
              actionLabel="Refresh"
              onAction={refresh}
            />
          )
        }
      />
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  header: { paddingHorizontal: Spacing.md, paddingTop: Spacing.lg, paddingBottom: Spacing.sm },
  list: { paddingHorizontal: Spacing.md, paddingBottom: Spacing.xl },
  grid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: GRID_GAP,
  },
  footer: { alignItems: 'center', gap: Spacing.sm, paddingTop: Spacing.lg },
  skeletonTitle: { height: 22, width: '55%', marginVertical: Spacing.md },
  skeletonThumb: { aspectRatio: 9 / 16 },
});
