import 'package:flutter/material.dart';

import 'data/models.dart';

/// Colours of the website (frontend/css/theme.css).
abstract final class Palette {
  static const ink = Color(0xFF111827);
  static const text = Color(0xFF4B5563);
  static const muted = Color(0xFF6B7280);
  static const faint = Color(0xFF9CA3AF);
  static const line = Color(0xFFE5E7EB);
  static const field = Color(0xFFF1F2F4);
  static const page = Color(0xFFF5F6F8);
  static const brand = Color(0xFFE11D48);
  static const green = Color(0xFF16A34A);
  static const amber = Color(0xFFD97706);
  static const red = Color(0xFFDC2626);
  static const blue = Color(0xFF1D4ED8);
}

Color statusColor(TipStatus status) => switch (status) {
  TipStatus.good || TipStatus.won => Palette.green,
  TipStatus.shaky => Palette.amber,
  TipStatus.lost => Palette.red,
  TipStatus.open || TipStatus.voided => Palette.faint,
};

ThemeData buildTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: Palette.brand,
    primary: Palette.brand,
    onPrimary: Colors.white,
    surface: Colors.white,
    // Dialogs, menus and pickers: white instead of a tint of the brand colour.
    surfaceContainerLow: Colors.white,
    surfaceContainer: Colors.white,
    surfaceContainerHigh: Colors.white,
    surfaceContainerHighest: Palette.field,
    onSurface: Palette.ink,
    error: Palette.red,
    onSurfaceVariant: Palette.text,
    outline: Palette.faint,
    outlineVariant: Palette.line,
  );
  final rounded = RoundedRectangleBorder(borderRadius: BorderRadius.circular(14));
  const label = TextStyle(fontFamily: 'Inter', fontSize: 15, fontWeight: FontWeight.w700);
  return ThemeData(
    colorScheme: scheme,
    fontFamily: 'Inter',
    scaffoldBackgroundColor: Palette.page,
    dividerColor: Palette.line,
    appBarTheme: const AppBarTheme(
      backgroundColor: Colors.white,
      foregroundColor: Palette.ink,
      surfaceTintColor: Colors.transparent,
      centerTitle: false,
      titleSpacing: 16,
      shape: Border(bottom: BorderSide(color: Palette.line)),
      titleTextStyle: TextStyle(
        fontFamily: 'Inter',
        fontSize: 17,
        fontWeight: FontWeight.w800,
        color: Palette.ink,
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(64, 50),
        shape: rounded,
        textStyle: label,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(64, 50),
        foregroundColor: Palette.ink,
        side: const BorderSide(color: Palette.line),
        backgroundColor: Colors.white,
        shape: rounded,
        textStyle: label,
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Palette.field,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      labelStyle: const TextStyle(color: Palette.text),
      hintStyle: const TextStyle(color: Palette.muted),
      // Labels move up inside of the field with this border, not onto its edge.
      border: UnderlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: BorderSide.none,
      ),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: Colors.white,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.white,
      surfaceTintColor: Colors.transparent,
      indicatorColor: const Color(0xFFFFE4E6),
      labelTextStyle: WidgetStateProperty.all(
        const TextStyle(fontFamily: 'Inter', fontSize: 12, fontWeight: FontWeight.w600),
      ),
    ),
    snackBarTheme: const SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: Palette.ink,
    ),
  );
}
