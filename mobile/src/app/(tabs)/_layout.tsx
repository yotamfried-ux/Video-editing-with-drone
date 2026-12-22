import { Platform, useWindowDimensions } from 'react-native';
import { Tabs } from 'expo-router';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Colors, WIDE_BREAKPOINT } from '@/shared/constants/theme';
import { NAV_RAIL_WIDTH } from '@/shared/constants/layout';

export default function TabsLayout() {
  // A bottom bar suits a thumb; on a desktop window the same two entries sit at the side.
  const wide = useWindowDimensions().width >= WIDE_BREAKPOINT;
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
          // The browser reserves no safe area, and the default height cuts the labels.
          ...(Platform.OS === 'web' ? { height: 70, paddingTop: 6, paddingBottom: 8 } : null),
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
          tabBarIcon: ({ color, focused }) => (
            <MaterialCommunityIcons name={focused ? 'play-box-multiple' : 'play-box-multiple-outline'} size={24} color={color} />
          ),
        }}
      />
      <Tabs.Screen
        name="profile"
        options={{
          title: 'Profile',
          tabBarIcon: ({ color, focused }) => (
            <MaterialCommunityIcons name={focused ? 'account-circle' : 'account-circle-outline'} size={24} color={color} />
          ),
        }}
      />
    </Tabs>
  );
}
