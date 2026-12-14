import SwiftUI

#if os(macOS)
private typealias SourceFont = NSFont
private typealias SourceColor = NSColor
private typealias SourceRepresentable = NSViewRepresentable
private typealias SourceDelegate = NSTextViewDelegate
#else
private typealias SourceFont = UIFont
private typealias SourceColor = UIColor
private typealias SourceRepresentable = UIViewRepresentable
private typealias SourceDelegate = UITextViewDelegate
#endif

enum PageSourceFile: String, Identifiable, CaseIterable {
    case html = "HTML", css = "CSS", javascript = "JS", bindings = "Sources", actions = "Actions"
    var id: Self { self }
    var key: WritableKeyPath<PageDocument, String> {
        switch self {
        case .html: \.html
        case .css: \.css
        case .javascript: \.javascript
        case .bindings: \.bindingsJson
        case .actions: \.actionsJson
        }
    }
}

private enum SourceColors {
    static let font = SourceFont.monospacedSystemFont(ofSize: 14, weight: .regular)
    #if os(macOS)
    static let plain = SourceColor.textColor
    #else
    static let plain = SourceColor.label
    #endif

    // The capture groups are comments, strings, keywords, tags or properties, and numbers.
    private static let tokens = try? NSRegularExpression(
        pattern: #"(?m)(//[^\n]*|/\*[\s\S]{0,4096}?\*/|<!--[\s\S]{0,4096}?-->)|("[^"\n]*"|'[^'\n]*'|`[^`\n]*`)|(\b(?:let|const|var|function|if|else|return|new|class|for|of|in|while|async|await|try|catch|throw|true|false|null|undefined|nex)\b)|(</?[\w:-]+|\b[\w-]{1,128}(?=\s{0,20}:))|(\b\d+(?:\.\d+)?)"#
    )

    static func highlight(_ storage: NSTextStorage) {
        let range = NSRange(location: 0, length: storage.length)
        storage.beginEditing()
        defer { storage.endEditing() }
        storage.addAttributes([.font: font, .foregroundColor: plain], range: range)
        guard range.length <= 128 * 1024, let tokens else { return }
        let palette: [SourceColor] = [.systemGray, .systemGreen, .systemPurple, .systemBlue, .systemOrange]
        tokens.enumerateMatches(in: storage.string, range: range) { match, _, _ in
            guard let match else { return }
            for (index, color) in palette.enumerated() where match.range(at: index + 1).location != NSNotFound {
                storage.addAttribute(.foregroundColor, value: color, range: match.range)
                break
            }
        }
    }
}

struct PageCodeEditor: SourceRepresentable {
    @Binding var text: String

    @MainActor
    final class Coordinator: NSObject, SourceDelegate {
        var binding: Binding<String>
        var updating = false

        init(_ binding: Binding<String>) { self.binding = binding }

        private func edited(_ storage: NSTextStorage) {
            guard !updating else { return }
            updating = true
            defer { updating = false }
            binding.wrappedValue = storage.string
            SourceColors.highlight(storage)
        }

        func apply(_ text: Binding<String>, to storage: NSTextStorage) {
            binding = text
            guard storage.string != text.wrappedValue, !updating else { return }
            updating = true
            defer { updating = false }
            storage.replaceCharacters(in: NSRange(location: 0, length: storage.length), with: text.wrappedValue)
            SourceColors.highlight(storage)
        }

        #if os(macOS)
        func textDidChange(_ notification: Notification) {
            if let view = notification.object as? NSTextView, !view.hasMarkedText(), let storage = view.textStorage {
                edited(storage)
            }
        }
        #else
        func textViewDidChange(_ textView: UITextView) {
            if textView.markedTextRange == nil { edited(textView.textStorage) }
        }
        #endif
    }

    func makeCoordinator() -> Coordinator { Coordinator($text) }

    #if os(macOS)
    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        guard let view = scroll.documentView as? NSTextView else { return scroll }
        view.isRichText = false
        view.allowsUndo = true
        view.isAutomaticQuoteSubstitutionEnabled = false
        view.isAutomaticDashSubstitutionEnabled = false
        view.isAutomaticTextReplacementEnabled = false
        view.isAutomaticSpellingCorrectionEnabled = false
        view.isContinuousSpellCheckingEnabled = false
        view.isAutomaticLinkDetectionEnabled = false
        view.isAutomaticDataDetectionEnabled = false
        if #available(macOS 15, *) { view.writingToolsBehavior = .none }
        view.font = SourceColors.font
        view.textContainerInset = NSSize(width: 8, height: 10)
        view.delegate = context.coordinator
        return scroll
    }

    func updateNSView(_ view: NSScrollView, context: Context) {
        guard let editor = view.documentView as? NSTextView, !editor.hasMarkedText(), let storage = editor.textStorage
        else { return }
        context.coordinator.apply($text, to: storage)
    }
    #else
    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.font = SourceColors.font
        view.textContainerInset = UIEdgeInsets(top: 10, left: 8, bottom: 10, right: 8)
        view.smartQuotesType = .no
        view.smartDashesType = .no
        view.smartInsertDeleteType = .no
        view.autocorrectionType = .no
        view.autocapitalizationType = .none
        view.spellCheckingType = .no
        view.keyboardDismissMode = .interactive
        if #available(iOS 18, *) { view.writingToolsBehavior = .none }
        view.delegate = context.coordinator
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        if view.markedTextRange == nil { context.coordinator.apply($text, to: view.textStorage) }
    }
    #endif
}
