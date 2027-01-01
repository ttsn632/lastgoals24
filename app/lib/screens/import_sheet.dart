import 'package:cunning_document_scanner/cunning_document_scanner.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import '../data/models.dart';
import '../data/photo.dart';
import '../scope.dart';
import '../theme.dart';
import 'bookmaker_picker.dart';
import 'draft_screen.dart';

/// "Schein hinzufügen": the ways a slip gets into the app.
Future<void> showImportSheet(BuildContext context) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  useSafeArea: true,
  builder: (sheet) {
    void run(Future<void> Function(BuildContext context) action) {
      Navigator.pop(sheet);
      action(context);
    }

    final account = AccountScope.read(context);
    final scan = account.account!.scan.available;
    final bookmaker = account.importsFromBookmaker;
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            const Text(
              'Schein hinzufügen',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
            ),
            if (scan) ...[
              if (bookmaker)
                _Way(
                  icon: Icons.download,
                  title: 'Aus Wettkonto importieren',
                  text: 'Beim Anbieter einloggen, Schein öffnen, fertig',
                  highlighted: true,
                  onTap: () => run(openBookmakerPicker),
                ),
              _Way(
                icon: Icons.document_scanner_outlined,
                title: 'Papierschein scannen',
                text: 'Für Scheine aus dem Wettbüro',
                onTap: () => run(_scan),
              ),
              _Way(
                icon: Icons.photo_library_outlined,
                title: 'Foto oder Screenshot',
                text: 'Aus deiner Galerie',
                onTap: () => run(_gallery),
              ),
              _Way(
                icon: Icons.attach_file,
                title: 'Datei wählen',
                text: 'PDF oder Bild',
                onTap: () => run(_file),
              ),
            ] else
              const Text(
                'Das Auslesen von Scheinen ist auf dem Server gerade nicht eingerichtet. '
                'Du kannst deinen Schein von Hand eintragen.',
                style: TextStyle(color: Palette.text),
              ),
            _Way(
              icon: Icons.edit_outlined,
              title: 'Von Hand eintragen',
              text: 'Tipps und Einsatz selbst tippen',
              onTap: () => run((context) => openDraft(context, DraftSlip())),
            ),
            if (scan)
              Text(
                '${bookmaker ? 'Bild oder Text gehen' : 'Das Bild geht'} zum Auslesen an '
                'den KI-Dienst Claude (Anthropic). '
                'Der Server speichert davon nur den Schein, den du bestätigst. Das Bild '
                'bleibt als Originalschein auf deinem Handy. '
                'Verdecke Namen und Kundennummern.',
                style: const TextStyle(color: Palette.muted, fontSize: 11, height: 1.45),
              ),
          ],
        ),
      ),
    );
  },
);

class _Way extends StatelessWidget {
  const _Way({
    required this.icon,
    required this.title,
    required this.text,
    required this.onTap,
    this.highlighted = false,
  });

  final IconData icon;
  final String title;
  final String text;
  final VoidCallback onTap;
  final bool highlighted;

  @override
  Widget build(BuildContext context) => Material(
    color: highlighted ? const Color(0xFFFFF1F2) : Colors.white,
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(14),
      side: BorderSide(
        color: highlighted ? Palette.brand : Palette.line,
        width: highlighted ? 2 : 1,
      ),
    ),
    clipBehavior: Clip.antiAlias,
    child: ListTile(
      onTap: onTap,
      leading: Container(
        width: 40,
        height: 40,
        decoration: BoxDecoration(
          color: highlighted ? Palette.brand : Palette.field,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Icon(icon, size: 20, color: highlighted ? Colors.white : Palette.ink),
      ),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
      subtitle: Text(text, style: const TextStyle(color: Palette.text, fontSize: 12)),
    ),
  );
}

// The ways that end in an image

/// The document camera of the system: it finds the edges of the slip and crops to them.
Future<void> _scan(BuildContext context) => _pick(context, () async {
  final result = await CunningDocumentScanner.scanDocuments(noOfPages: 1);
  return result == null || result.images.isEmpty ? null : Photo.read(result.images.first);
});

Future<void> _gallery(BuildContext context) => _pick(context, () async {
  final image = await ImagePicker().pickImage(
    source: ImageSource.gallery,
    requestFullMetadata: false,
  );
  return image?.readAsBytes();
});

Future<void> _file(BuildContext context) => _pick(context, () async {
  final file = await FilePicker.pickFile(
    type: FileType.custom,
    allowedExtensions: const ['pdf', 'jpg', 'jpeg', 'png', 'heic', 'heif'],
  );
  if (file == null) return null;
  final data = await file.readAsBytes();
  if (!Photo.isPdf(data)) return data;
  final pages = await Photo.pdfPages(data);
  if (!context.mounted) return null;
  final page = pages == 1 ? 1 : await _askForPage(context, pages);
  return page == null ? null : Photo.pdfPage(data, page);
});

Future<int?> _askForPage(BuildContext context, int pages) => showDialog<int>(
  context: context,
  builder: (context) => SimpleDialog(
    title: const Text('Auf welcher Seite steht der Schein?'),
    children: [
      for (var page = 1; page <= pages; page++)
        SimpleDialogOption(
          onPressed: () => Navigator.pop(context, page),
          child: Text('Seite $page'),
        ),
    ],
  ),
);

Future<void> _pick(BuildContext context, Future<Uint8List?> Function() pick) async {
  final messenger = ScaffoldMessenger.of(context);
  final Uint8List image;
  try {
    final picked = await pick();
    if (picked == null) return;
    image = await Photo.fit(picked);
  } on CunningDocumentScannerException catch (error) {
    messenger.showSnackBar(
      SnackBar(
        content: Text(
          error.code == 'permission_denied'
              ? 'Ohne Kamera geht der Scan nicht. Erlaube sie in den Einstellungen des '
                    'Handys oder nimm ein Foto aus der Galerie.'
              : 'Der Scan hat nicht geklappt. Versuch es noch mal.',
        ),
      ),
    );
    return;
  } on Object catch (error) {
    if (error is! PlatformException && error is! FormatException && error is! Exception) {
      rethrow;
    }
    messenger.showSnackBar(
      const SnackBar(
        content: Text(
          'Die Datei konnte nicht gelesen werden. Nimm ein Bild oder ein PDF.',
        ),
      ),
    );
    return;
  }
  if (!context.mounted) return;
  await readSlip(
    context,
    preview: image,
    read: (api) => api.scanPhoto(image),
    origin: SlipOrigin.photo,
  );
}
