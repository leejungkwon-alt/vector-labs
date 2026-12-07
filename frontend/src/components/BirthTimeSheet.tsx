import React, { useState } from 'react';
import { View, Text, Modal, TouchableOpacity, StyleSheet, Platform } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useT } from '@/i18n';
import { parseTimeSheetValue } from './DateTimeField';

// 🌟 BirthDateWheelPicker 와 같은 시트 구조/스타일을 재사용합니다.
//  (어두운 배경 오버레이 → 하단 시트(웹은 흰색) → 상단 "취소 / 제목 / 확인" → 한 줄 선택)
const isWeb = Platform.OS === 'web';
const textColor = isWeb ? '#000000' : '#FFFFFF';

interface Props {
  visible: boolean;
  onClose: () => void;
  /** 확인 시에만 호출된다(시·분 둘 다 선택됐을 때). */
  onConfirm: (hour: number, minute: number) => void;
  /** 시트를 열 때 표시할 시·분(미선택이면 null). */
  selected: { hour: number | null; minute: number | null };
}

export default function BirthTimeSheet({ visible, onClose, onConfirm, selected }: Props) {
  const t = useT();
  const insets = useSafeAreaInsets();
  const sheetBottomPadding =
    Platform.OS === 'web' ? 10 : Platform.OS === 'ios' ? 30 : Math.max(insets.bottom, 40) + 8;

  // 시트를 열 때마다 부모의 현재 선택값에서 시작한다(값이 있으면 그 값이 선택된 상태로 열린다).
  const [hour, setHour] = useState<number | null>(selected.hour);
  const [minute, setMinute] = useState<number | null>(selected.minute);
  const [error, setError] = useState(false);

  const renderSelect = (
    value: number | null,
    list: number[],
    onChange: (v: number | null) => void,
    ariaLabel: string,
    placeholder: string,
    suffixKey: 'datePicker.hourSuffix' | 'datePicker.minuteSuffix',
    flex: number,
  ) => (
    <View style={[styles.field, { flex }]}>
      <Text style={styles.fieldText} numberOfLines={1}>
        {value === null ? placeholder : `${value}${t(suffixKey)}`}
        <Text style={styles.arrow}>{' ▾'}</Text>
      </Text>
      {/* 보이는 글자는 직접 그리고, 투명 select 가 터치를 받아 목록을 연다(날짜 시트의 안드로이드 필드와 같은 방식). */}
      <select
        aria-label={ariaLabel}
        value={value === null ? '' : String(value)}
        onChange={(e) => {
          const v = String((e?.target as any)?.value ?? '');
          setError(false);
          onChange(v === '' ? null : Number(v));
        }}
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          width: '100%',
          height: '100%',
          opacity: 0,
          border: 0,
          padding: 0,
          margin: 0,
          cursor: 'pointer',
        }}
      >
        <option value="">{placeholder}</option>
        {list.map((n) => (
          <option key={n} value={String(n)}>
            {n}
            {t(suffixKey)}
          </option>
        ))}
      </select>
    </View>
  );

  const sheetBody = (
    <>
      <View style={styles.header}>
        <TouchableOpacity onPress={onClose}>
          <Text style={styles.cancelText}>{t('datePicker.cancel')}</Text>
        </TouchableOpacity>
        <Text style={styles.title}>{t('datePicker.timeTitle')}</Text>
        <TouchableOpacity
          onPress={() => {
            // 둘 다 골랐을 때만 확정. 하나라도 비면 시트를 닫지 않고 안내만 한다.
            if (!parseTimeSheetValue(hour, minute)) {
              setError(true);
              return;
            }
            onConfirm(hour as number, minute as number);
            onClose();
          }}
        >
          <Text style={styles.confirmText}>{t('datePicker.confirm')}</Text>
        </TouchableOpacity>
      </View>

      <View style={styles.row}>
        {renderSelect(hour, HOURS, setHour, t('datePicker.hour'), t('datePicker.hour'), 'datePicker.hourSuffix', 1)}
        {renderSelect(minute, MINUTES, setMinute, t('datePicker.minute'), t('datePicker.minute'), 'datePicker.minuteSuffix', 1)}
      </View>

      {error && <Text style={styles.errorText}>{t('datePicker.timeIncomplete')}</Text>}
    </>
  );

  if (!visible) return null;

  // 웹(텔레그램 웹뷰 포함): React Native Modal 대신 fixed 오버레이 사용
  if (Platform.OS === 'web') {
    return (
      <View style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, zIndex: 9999, touchAction: 'manipulation' } as any}>
        <View style={styles.overlay}>
          <View style={[styles.bottomSheet, { paddingBottom: sheetBottomPadding }]}>{sheetBody}</View>
        </View>
      </View>
    );
  }

  return (
    <Modal visible={visible} transparent animationType="slide">
      <View style={styles.overlay}>
        <View style={[styles.bottomSheet, { paddingBottom: sheetBottomPadding }]}>{sheetBody}</View>
      </View>
    </Modal>
  );
}

// 시·분 목록. "다음"을 누르기 전에는 강제로 값을 채우지 않는다.
const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 60 }, (_, i) => i);

const styles = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.6)', justifyContent: 'flex-end' },
  bottomSheet: {
    backgroundColor: isWeb ? '#FFFFFF' : '#2A2A2A', // 웹이면 흰색 배경, 앱이면 다크그레이
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    paddingBottom: Platform.OS === 'ios' ? 30 : 10,
  },
  header: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingHorizontal: 20,
    paddingVertical: 15,
    borderBottomWidth: 1,
    borderBottomColor: isWeb ? '#E0E0E0' : '#444',
  },
  title: { color: isWeb ? '#000' : '#FFF', fontSize: 16, fontWeight: 'bold' },
  cancelText: { color: '#888', fontSize: 16 },
  confirmText: { color: '#4A90E2', fontSize: 16, fontWeight: 'bold' },
  // 한 줄에 같은 폭으로 나란히 놓인 시/분 선택 칸
  row: { flexDirection: 'row', paddingHorizontal: 12, paddingVertical: 18 },
  field: {
    height: 52,
    marginHorizontal: 4,
    borderRadius: 12,
    backgroundColor: '#3A3A3A',
    alignItems: 'center',
    justifyContent: 'center',
  },
  fieldText: { color: '#FFFFFF', fontSize: 18, fontWeight: '600' },
  arrow: { color: '#9A9A9A', fontSize: 14, fontWeight: '400' },
  errorText: { color: '#D9534F', fontSize: 12, textAlign: 'center', paddingBottom: 8, paddingHorizontal: 16 },
});
