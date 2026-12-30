import React from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Tabs } from 'expo-router';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { ui } from '@/shared/lib/ui';
import { Colors, WIDE_BREAKPOINT } from '@/shared/constants/theme';
import { NAV_RAIL_WIDTH } from '@/shared/constants/layout';

type IconName = React.ComponentProps<typeof MaterialCommunityIcons>['name'];

/** The chosen entry is marked by a pill and a filled icon, not by colour alone. The side menu draws its own pill. */
function TabIcon({ name, color, focused, pill }: { name: IconName; color: string; focused: boolean; pill: boolean }) {
  return (
    <View style={[styles.icon, focused && pill && styles.iconOn]} {...ui('state')}>
      <MaterialCommunityIcons name={focused ? name : `${name}-outline` as IconName} size={24} color={color} />
    </View>
  );
}

export default function TabsLayout() {
  // A bottom bar suits a thumb; on a desktop window the same two entries sit at the side.
  const wide = useWindowDimensions().width >= WIDE_BREAKPOINT;
  const { bottom } = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarPosition: wide ? 'left' : 'bottom',
        tabBarVariant: wide ? 'material' : 'uikit',
        tabBarLabelPosition: wide ? 'below-icon' : undefined,
        tabBarStyle: wide ? {
          backgroundColor: Colors.card,
          borderRightColor: 'rgba(255,255,255,0.06)',
          width: NAV_RAIL_WIDTH,
          minWidth: NAV_RAIL_WIDTH,
          maxWidth: NAV_RAIL_WIDTH,
          paddingTop: 16,
        } : {
          backgroundColor: Colors.card,
          borderTopColor: 'rgba(255,255,255,0.06)',
          borderTopWidth: 1,
          // The default height cuts the labels; the home bar of a phone comes on top of ours.
          height: 70 + bottom,
          paddingTop: 6,
          paddingBottom: 8 + bottom,
        },
        tabBarActiveTintColor: Colors.accent,
        tabBarInactiveTintColor: Colors.textSecondary,
        tabBarLabelStyle: {
          fontSize: 11,
          lineHeight: 16,
          fontFamily: 'PlusJakartaSans_500Medium',
        },
      }}
    >
      <Tabs.Screen
        name="discover"
        options={{
          title: 'Discover',
          tabBarIcon: ({ color, focused }) => <TabIcon name="play-box-multiple" color={color} focused={focused} pill={!wide} />,
        }}
      />
      <Tabs.Screen
        name="profile"
        options={{
          title: 'Profile',
          tabBarIcon: ({ color, focused }) => <TabIcon name="account-circle" color={color} focused={focused} pill={!wide} />,
        }}
      />
    </Tabs>
  );
}

const styles = StyleSheet.create({
  icon: { width: 56, height: 30, borderRadius: 15, alignItems: 'center', justifyContent: 'center' },
  iconOn: { backgroundColor: 'rgba(0,229,255,0.14)' },
});
