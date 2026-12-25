import 'package:flutter/widgets.dart';

import 'data/account_model.dart';
import 'data/push.dart';

/// Gives every screen the account; screens rebuild when it changes.
class AccountScope extends InheritedNotifier<AccountModel> {
  const AccountScope({
    super.key,
    required AccountModel account,
    required this.push,
    required super.child,
  }) : super(notifier: account);

  final Push push;

  static AccountModel of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AccountScope>()!.notifier!;

  /// Without rebuilding, for callbacks.
  static AccountModel read(BuildContext context) =>
      context.getInheritedWidgetOfExactType<AccountScope>()!.notifier!;

  static Push pushOf(BuildContext context) =>
      context.getInheritedWidgetOfExactType<AccountScope>()!.push;
}
