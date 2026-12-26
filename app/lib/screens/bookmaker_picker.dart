import 'package:flutter/material.dart';

import '../logic/bookmakers.dart';
import '../theme.dart';
import '../widgets/common.dart';
import 'bookmaker_browser.dart';

Future<void> openBookmakerPicker(BuildContext context) => Navigator.push(
  context,
  MaterialPageRoute<void>(builder: (_) => const BookmakerPicker()),
);

/// "Wo hast du gewettet?"
class BookmakerPicker extends StatelessWidget {
  const BookmakerPicker({super.key});

  void _open(BuildContext context, String name, Uri url, {bool direct = true}) =>
      Navigator.pushReplacement(
        context,
        MaterialPageRoute<void>(
          fullscreenDialog: true,
          builder: (_) => BookmakerBrowser(name: name, url: url, direct: direct),
        ),
      );

  Future<void> _other(BuildContext context) async {
    final url = await showDialog<Uri>(
      context: context,
      builder: (_) => const _AddressDialog(),
    );
    if (url == null || !context.mounted) return;
    _open(context, nameFromHost(url.host), url, direct: false);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Wo hast du gewettet?')),
    body: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text(
          'Du loggst dich gleich direkt beim Anbieter ein. '
          'Lastgoals24 sieht dein Passwort nie.',
          style: TextStyle(color: Palette.text, height: 1.45),
        ),
        const SizedBox(height: 14),
        GridView.extent(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          maxCrossAxisExtent: 220,
          mainAxisExtent: 78 + MediaQuery.textScalerOf(context).scale(28),
          mainAxisSpacing: 10,
          crossAxisSpacing: 10,
          children: [
            for (final bookmaker in bookmakers)
              Material(
                color: Colors.white,
                borderRadius: BorderRadius.circular(14),
                clipBehavior: Clip.antiAlias,
                elevation: 1,
                shadowColor: const Color(0x33000000),
                child: InkWell(
                  onTap: () => _open(
                    context,
                    bookmaker.name,
                    Uri.parse(bookmaker.url),
                    direct: bookmaker.direct,
                  ),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Container(
                          width: 40,
                          height: 40,
                          alignment: Alignment.center,
                          decoration: BoxDecoration(
                            color: bookmaker.color,
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: ExcludeSemantics(
                            child: Text(
                              bookmaker.initials,
                              style: const TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ),
                        ),
                        FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Text(
                            bookmaker.name,
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
          ],
        ),
        const SizedBox(height: 10),
        OutlinedButton(
          onPressed: () => _other(context),
          child: const Text('+ Anderer Anbieter · Adresse eingeben'),
        ),
        const LegalNote(),
      ],
    ),
  );
}

class _AddressDialog extends StatefulWidget {
  const _AddressDialog();

  @override
  State<_AddressDialog> createState() => _AddressDialogState();
}

class _AddressDialogState extends State<_AddressDialog> {
  Uri? _url;

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Adresse des Anbieters'),
    content: TextField(
      autofocus: true,
      autocorrect: false,
      keyboardType: TextInputType.url,
      decoration: const InputDecoration(hintText: 'www.anbieter.de'),
      onChanged: (text) => setState(() => _url = parseAddress(text)),
      onSubmitted: (_) {
        if (_url != null) Navigator.pop(context, _url);
      },
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Abbrechen')),
      TextButton(
        onPressed: _url == null ? null : () => Navigator.pop(context, _url),
        child: const Text('Öffnen'),
      ),
    ],
  );
}
