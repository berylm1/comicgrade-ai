import React, { useState } from 'react';
import { ScrollView, Text, TextInput, View } from 'react-native';

import { api } from '../lib/api';
import type { GradeOutcome, Grader } from '../types';
import { Button, colors } from './ui';

// The 10-point scale, highest first (the same steps the backend accepts).
const STEPS = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 8.5, 8.0, 7.5, 7.0, 6.5, 6.0, 5.5, 5.0, 4.5, 4.0, 3.5, 3.0, 2.5, 2.0, 1.8, 1.5, 1.0, 0.5];
const GRADERS: { id: Grader; label: string }[] = [
  { id: 'cgc', label: 'CGC' },
  { id: 'cbcs', label: 'CBCS' },
  { id: 'pgx', label: 'PGX' },
];

function Chip({ label, on, onPress }: { label: string; on: boolean; onPress: () => void }) {
  return (
    <Text
      accessibilityRole="radio"
      accessibilityState={{ selected: on }}
      onPress={onPress}
      className="rounded-full border px-3 py-1 text-xs font-bold mr-2"
      style={{ borderColor: on ? colors.yellow : colors.ink800, color: on ? colors.yellow : colors.muted }}
    >
      {label}
    </Text>
  );
}

/** Professional grade vs the AI estimate, or a form to record one. */
export default function GradeOutcomeCard({
  comicId,
  outcome,
  canRecord,
  onSaved,
}: {
  comicId: string;
  outcome: GradeOutcome | null;
  canRecord: boolean;
  onSaved: (o: GradeOutcome) => void;
}) {
  const [open, setOpen] = useState(false);
  const [grader, setGrader] = useState<Grader>('cgc');
  const [grade, setGrade] = useState<number | null>(null);
  const [cert, setCert] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (outcome) {
    const c = outcome.comparison;
    const name = GRADERS.find((g) => g.id === outcome.grader)?.label ?? outcome.grader.toUpperCase();
    return (
      <View className="rounded-3xl bg-ink-900 border border-ink-800 p-4">
        <Text className="text-[10px] uppercase tracking-widest text-neutral-400">Professional grade</Text>
        <Text className="text-pop-yellow text-3xl font-display mt-1">
          {name} {outcome.grade.toFixed(1)}
        </Text>
        {outcome.cert_number ? <Text className="text-neutral-400 text-xs">Cert #{outcome.cert_number}</Text> : null}
        {c ? (
          <Text className="text-neutral-300 mt-2">
            Our AI estimated {c.ai_grade.toFixed(1)} (likely {c.ai_grade_low} to {c.ai_grade_high}):{' '}
            <Text style={{ color: c.within_half ? colors.green : colors.orange }}>
              {c.difference === 0
                ? 'exactly right'
                : `${Math.abs(c.difference).toFixed(1)} ${c.difference > 0 ? 'high' : 'low'}`}
              {c.within_half ? ', within half a point' : ''}
            </Text>
            .
          </Text>
        ) : (
          <Text className="text-neutral-400 mt-2 text-xs">This book wasn't scanned, so there's no AI estimate to compare.</Text>
        )}
        <Text className="text-neutral-500 text-xs mt-2">Thanks: results like this one are how the grading gets better.</Text>
      </View>
    );
  }

  if (!canRecord) return null;

  if (!open) {
    return (
      <View className="rounded-3xl bg-ink-900 border border-ink-800 p-4">
        <Text className="text-white font-bold">Got it professionally graded?</Text>
        <Text className="text-neutral-400 text-xs mt-1">
          Record the result to see how close our estimate was. It also helps make future grades more accurate.
        </Text>
        <View className="mt-3">
          <Button label="Record the grade" tone="ghost" onPress={() => setOpen(true)} />
        </View>
      </View>
    );
  }

  const save = async () => {
    if (grade == null) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.recordGradeOutcome(comicId, { grader, grade, cert_number: cert.trim() || null }));
    } catch (err: any) {
      setError(err?.message ?? 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  return (
    <View className="rounded-3xl bg-ink-900 border border-pop-yellow/60 p-4">
      <Text className="text-white font-bold">Record the professional grade</Text>
      <Text className="text-neutral-400 text-xs mt-3 mb-1">Grading company</Text>
      <View className="flex-row">
        {GRADERS.map((g) => (
          <Chip key={g.id} label={g.label} on={grader === g.id} onPress={() => setGrader(g.id)} />
        ))}
      </View>
      <Text className="text-neutral-400 text-xs mt-3 mb-1">Grade on the label</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false}>
        {STEPS.map((s) => (
          <Chip key={s} label={s.toFixed(1)} on={grade === s} onPress={() => setGrade(s)} />
        ))}
      </ScrollView>
      <Text className="text-neutral-400 text-xs mt-3 mb-1">Certificate number (optional)</Text>
      <TextInput
        value={cert}
        onChangeText={(t) => setCert(t.replace(/[^0-9-]/g, ''))}
        placeholder="e.g. 4012345678"
        placeholderTextColor={colors.muted}
        keyboardType="number-pad"
        maxLength={20}
        accessibilityLabel="Certificate number"
        className="rounded-xl border bg-ink-950 px-3 py-2 text-white"
        style={{ borderColor: colors.ink800 }}
      />
      {error ? <Text className="text-pop-red mt-2 text-xs">{error}</Text> : null}
      <View className="mt-3 gap-2">
        <Button label={busy ? 'Saving…' : 'Save result'} onPress={save} disabled={grade == null || busy} />
        <Button label="Cancel" tone="ghost" onPress={() => setOpen(false)} />
      </View>
    </View>
  );
}
