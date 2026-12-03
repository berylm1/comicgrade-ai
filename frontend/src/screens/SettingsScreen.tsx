import React, { useCallback, useEffect, useState } from 'react';
import { ScrollView, Switch, Text, View } from 'react-native';

import { api } from '../lib/api';
import { AUTH_ENABLED, useAuth } from '../lib/auth';
import { Button, colors, LoadingDots } from '../components/ui';

/** Account settings: the "Help improve grading" photo consent, and sign out. */
export default function SettingsScreen() {
  const { email, signOut } = useAuth();
  const [optIn, setOptIn] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    api.getTrainingOptIn().then(setOptIn).catch(() => setOptIn(false));
  }, []);

  const toggle = useCallback(async (on: boolean) => {
    setBusy(true);
    setMessage(null);
    try {
      setOptIn(await api.setTrainingOptIn(on));
      setMessage(
        on
          ? 'Thanks. Photos from your next scans will be kept to help improve grading.'
          : 'Turned off. Photos kept from your earlier scans have been deleted.',
      );
    } catch (err: any) {
      setMessage(err?.message ?? 'Could not save the setting');
    } finally {
      setBusy(false);
    }
  }, []);

  return (
    <ScrollView className="flex-1 bg-ink-950" contentContainerStyle={{ padding: 20, paddingBottom: 40 }}>
      <Text className="text-white text-4xl font-display uppercase">Settings</Text>
      {email ? <Text className="text-neutral-400 mt-1">Signed in as {email}</Text> : null}

      <View className="rounded-3xl bg-ink-900 border border-ink-800 p-4 mt-5">
        <View className="flex-row items-center justify-between">
          <Text className="text-white font-bold text-base flex-1 pr-3">Help improve grading</Text>
          {optIn == null ? (
            <LoadingDots label="" />
          ) : (
            <Switch
              value={optIn}
              onValueChange={toggle}
              disabled={busy}
              accessibilityLabel="Help improve grading"
              trackColor={{ true: colors.yellow, false: colors.ink800 }}
            />
          )}
        </View>
        <Text className="text-neutral-300 mt-3 leading-5">
          When this is on, we keep the photos from your scans (front, back and spine). When you later record a
          book's professional grade, those photos and the real grade are used to test and train our grading, so
          estimates get closer to what CGC, CBCS and PGX would give.
        </Text>
        <Text className="text-neutral-400 mt-2 text-xs leading-5">
          Off by default. Photos are stored privately and never shown to anyone else. Turning this off deletes
          every photo kept so far. Your grades and collection are kept either way.
        </Text>
        {message ? <Text className="text-pop-cyan mt-3 text-xs">{message}</Text> : null}
      </View>

      {AUTH_ENABLED ? (
        <View className="mt-6">
          <Button label="Sign out" tone="ghost" onPress={signOut} />
        </View>
      ) : null}
    </ScrollView>
  );
}
