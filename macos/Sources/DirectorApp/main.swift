import AppKit
import WebKit
import CoreServices

final class DirectorApp: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, NSMenuItemValidation {
    var window: NSWindow!
    var web: WKWebView!
    var status: NSTextField!
    private let loadingCover = NSView()
    private var openingNavigation: WKNavigation?
    var server: Process?
    var logHandle: FileHandle?
    var root: URL!
    var base: URL!
    var closing = false
    var starting = false
    var pickerOpen = false
    /// 작업 비우기 is enabled only when the console says there is something to clear and no pipeline runs.
    var clearEnabled = false
    /// HanginIs family UI, decision 6 option A: this app is dark only (the WebGL stage), whatever the OS appearance.
    static let stageBackground = NSColor(srgbRed: 0x10 / 255.0, green: 0x12 / 255.0, blue: 0x14 / 255.0, alpha: 1)
    static let frameAutosaveName = "DirectorMainWindow"

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.appearance = NSAppearance(named: .darkAqua)
        // Refresh the on-disk bundle registration, used by Dock after exit.
        LSRegisterURL(Bundle.main.bundleURL as CFURL, true)
        if let iconURL = Bundle.main.url(forResource: "DirectorIcon", withExtension: "icns"),
           let icon = NSImage(contentsOf: iconURL) {
            NSApp.applicationIconImage = icon
        }
        let menu = NSMenu()
        let appItem = NSMenuItem(); menu.addItem(appItem)
        let appMenu = NSMenu(); appItem.submenu = appMenu
        let about = appMenu.addItem(withTitle: "AI Dev Director 정보", action: #selector(showAbout), keyEquivalent: ""); about.target = self
        appMenu.addItem(NSMenuItem.separator())
        // No shortcut on purpose: a reset must never be one keystroke away.
        let reset = appMenu.addItem(withTitle: "설정 초기화…", action: #selector(resetSettings), keyEquivalent: ""); reset.target = self
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "AI Dev Director 종료…", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let editItem = NSMenuItem(); menu.addItem(editItem)
        let edit = NSMenu(title: "편집"); editItem.submenu = edit
        edit.addItem(withTitle: "실행 취소", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "다시 실행", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(NSMenuItem.separator())
        for (title, selector, key) in [("잘라내기", "cut:", "x"), ("복사", "copy:", "c"), ("붙여넣기", "paste:", "v"), ("전체 선택", "selectAll:", "a")] {
            edit.addItem(withTitle: title, action: Selector(selector), keyEquivalent: key)
        }
        edit.addItem(NSMenuItem.separator())
        let clear = edit.addItem(withTitle: "작업 비우기", action: #selector(clearWorkspace), keyEquivalent: String(UnicodeScalar(NSBackspaceCharacter)!))
        clear.keyEquivalentModifierMask = [.command, .shift]; clear.target = self
        let viewItem = NSMenuItem(); menu.addItem(viewItem)
        let view = NSMenu(title: "보기"); viewItem.submenu = view
        let reload = view.addItem(withTitle: "콘솔 다시 연결", action: #selector(reconnect), keyEquivalent: "r"); reload.target = self
        let folder = view.addItem(withTitle: "프로젝트 폴더 열기…", action: #selector(selectProject), keyEquivalent: "o"); folder.target = self
        let windowItem = NSMenuItem(); menu.addItem(windowItem)
        let windows = NSMenu(title: "윈도우"); windowItem.submenu = windows
        windows.addItem(withTitle: "최소화", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "닫기", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.windowsMenu = windows
        NSApp.mainMenu = menu
        root = URL(fileURLWithPath: Bundle.main.object(forInfoDictionaryKey: "DirectorRoot") as? String ?? "")
        let configData = try? Data(contentsOf: root.appendingPathComponent("companion.json"))
        let config = configData.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
        let port = config?["port"] as? Int ?? 8081
        base = URL(string: "http://127.0.0.1:\(port)")!
        window = NSWindow(contentRect: NSRect(origin: .zero, size: DirectorApp.defaultWindowSize()), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "AI Dev Director"
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = DirectorApp.stageBackground
        window.minSize = NSSize(width: 800, height: 560)
        window.setFrameAutosaveName(DirectorApp.frameAutosaveName)
        window.center(); window.delegate = self
        let configuration = WKWebViewConfiguration()
        configuration.userContentController.add(self, name: "chooseFolder")
        // HanginIs family shell (console/family.js): 작업 비우기 availability and the window part of 설정 초기화…
        configuration.userContentController.add(self, name: "hanginisShell")
        let bridge = """
        (() => {
          const original = window.fetch.bind(window);
          let next = 0; const waiting = new Map();
          window.directorFolderResult = (id, path) => { const resolve = waiting.get(id); if (resolve) { waiting.delete(id); resolve(new Response(JSON.stringify({path}), {status:200, headers:{'Content-Type':'application/json'}})); } };
          window.fetch = (input, options) => {
            const url = new URL(typeof input === 'string' ? input : input.url, location.href);
            if (url.origin === location.origin && url.pathname === '/ops/pick-folder') {
              return new Promise(resolve => { const id=++next; waiting.set(id, resolve); window.webkit.messageHandlers.chooseFolder.postMessage(id); });
            }
            return original(input, options);
          };
        })();
        """
        configuration.userContentController.addUserScript(WKUserScript(source: bridge, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WKWebView(frame: window.contentView!.bounds, configuration: configuration)
        web.autoresizingMask = [.width, .height]; web.navigationDelegate = self; web.uiDelegate = self
        web.underPageBackgroundColor = DirectorApp.stageBackground
        window.contentView!.addSubview(web)
        // WebKit can still draw an opaque white document above underPageBackgroundColor.
        // Keep it rendering at full size behind a native cover from the very first window frame.
        loadingCover.frame = window.contentView!.bounds
        loadingCover.autoresizingMask = [.width, .height]
        loadingCover.wantsLayer = true
        loadingCover.layer?.backgroundColor = DirectorApp.stageBackground.cgColor
        window.contentView!.addSubview(loadingCover)
        status = NSTextField(wrappingLabelWithString: "서버에 연결하고 있습니다…")
        status.font = .systemFont(ofSize: 16); status.alignment = .center
        status.translatesAutoresizingMaskIntoConstraints = false
        loadingCover.addSubview(status)
        NSLayoutConstraint.activate([
            status.centerXAnchor.constraint(equalTo: loadingCover.centerXAnchor),
            status.centerYAnchor.constraint(equalTo: loadingCover.centerYAnchor),
            status.widthAnchor.constraint(lessThanOrEqualToConstant: 650)
        ])
        window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        reconnect()
    }

    func local(_ url: URL?) -> Bool {
        guard let url = url else { return false }
        return url.scheme == base.scheme && url.host == base.host && url.port == base.port
    }
    static func defaultWindowSize() -> NSSize {
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1200, height: 800)
        return NSSize(width: min(1320, screen.width - 60), height: min(850, screen.height - 60))
    }
    /// Runs a call on the console's family shell; `fallback` runs when the console is not loaded.
    func family(_ call: String, fallback: (() -> Void)? = nil) {
        guard local(web.url), !starting else { fallback?(); return }
        web.evaluateJavaScript("!!(window.HanginIsFamily && (window.HanginIsFamily.\(call)(), true))") { result, _ in
            if (result as? Bool) != true { fallback?() }
        }
    }
    @objc func clearWorkspace() { family("clearWorkspace") }
    @objc func resetSettings() { family("openResetSettings") }
    func validateMenuItem(_ menuItem: NSMenuItem) -> Bool {
        if menuItem.action == #selector(clearWorkspace) { return clearEnabled && local(web.url) && !starting }
        if menuItem.action == #selector(resetSettings) { return local(web.url) && !starting }
        return true
    }
    /// 설정 초기화…: forget the saved window frame and go back to the default size, centred.
    func resetWindowFrame() {
        UserDefaults.standard.removeObject(forKey: "NSWindow Frame " + DirectorApp.frameAutosaveName)
        window.setContentSize(DirectorApp.defaultWindowSize())
        window.center()
        window.saveFrame(usingName: DirectorApp.frameAutosaveName)
    }
    @objc func showAbout() {
        // The console's 정보 dialog (standard HanginIs About); the native panel when the console is not loaded.
        family("openAbout") { self.showNativeAbout() }
    }
    func showNativeAbout() {
        let credits = """
        Created by HanginIs, 2026.
        Built with Codex, Claude Code and Antigravity, with assistance from ChatGPT and Claude.

        HanginIs 수정판
        원본: DAVZD ai-dev-director v3.1.8 · v3.2.0 안전 수정 반영 (MIT License)

        수정 사항: macOS 전용 앱(Swift · WKWebView), 프로젝트별 테스트 명령 자동 감지, \
        검수한 결과만 반영 · 검증 안 한 결과는 자동 반영 안 함, 미션 판정 · 정지 처리 보강, \
        앱 종료 처리 개선, 콘솔 정리(솔로몬 연동 · 방송 모드 제거, 원본 화면 → 스테이지 복귀)

        고칠 항목은 Codex(OpenAI) · Antigravity(Google) · Claude(Anthropic) 세 AI의 \
        코드 분석 결과를 종합해 정했고, 코드 수정과 테스트는 Claude와 함께 했습니다.

        github.com/HanginIs/ai-dev-director
        """
        let style = NSMutableParagraphStyle(); style.alignment = .center
        let text = NSAttributedString(string: credits, attributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.labelColor, .paragraphStyle: style])
        NSApp.activate(ignoringOtherApps: true)
        NSApp.orderFrontStandardAboutPanel(options: [.credits: text])
    }
    @objc func reconnect() {
        guard !starting else { return }
        starting = true
        openingNavigation = nil
        loadingCover.isHidden = false
        status.stringValue = "서버에 연결하고 있습니다…"
        probe(remaining: 40, allowLaunch: true)
    }
    /// The console needs a session since v3.2.0: the token file (readable only by this user) unlocks it.
    func bridgeToken() -> String? {
        guard let raw = try? String(contentsOf: root.appendingPathComponent("data/solomon-bridge.token"), encoding: .utf8) else { return nil }
        let token = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return token.isEmpty ? nil : token
    }
    /// The login link sets the session cookie in this web view and redirects to the console (the token leaves the URL).
    func consoleURL() -> URL {
        guard let token = bridgeToken(), var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return base }
        parts.path = "/"; parts.queryItems = [URLQueryItem(name: "token", value: token)]
        return parts.url ?? base
    }
    func probe(remaining: Int, allowLaunch: Bool) {
        var request = URLRequest(url: base.appendingPathComponent("ops/roles")); request.timeoutInterval = 2
        if let token = bridgeToken() { request.setValue(token, forHTTPHeaderField: "X-Solomon-Bridge") }
        URLSession.shared.dataTask(with: request) { data, response, error in
            let json = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            let valid = (response as? HTTPURLResponse)?.statusCode == 200 && json?["roles"] != nil && json?["csrf"] is String
            DispatchQueue.main.async {
                if valid {
                    self.starting = false
                    self.openingNavigation = self.web.load(URLRequest(url: self.consoleURL()))
                    if self.openingNavigation == nil { self.fail("콘솔을 불러오지 못했어요. ⌘R로 다시 연결해 주세요.") }
                    return
                }
                if response != nil {
                    self.fail("설정된 포트에서 다른 응답이 왔습니다. 기존 서버와 companion.json의 포트를 확인해 주세요."); return
                }
                if allowLaunch && self.server?.isRunning != true {
                    do { try self.launchServer() } catch { self.fail("서버 시작 실패: \(error.localizedDescription)"); return }
                }
                guard remaining > 0 else { self.fail("서버에 연결하지 못했습니다. data/desktop-server.log를 확인한 뒤 보기 → 콘솔 다시 연결을 선택하세요."); return }
                if let process = self.server, !process.isRunning {
                    self.fail("서버가 종료됐습니다. data/desktop-server.log를 확인해 주세요."); return
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.probe(remaining: remaining - 1, allowLaunch: false) }
            }
        }.resume()
    }
    func fail(_ message: String) {
        openingNavigation = nil
        starting = false
        status.stringValue = message
        loadingCover.isHidden = false
    }
    func launchServer() throws {
        let process = Process()
        process.executableURL = root.appendingPathComponent(".venv/bin/python")
        process.arguments = ["-u", "companion_server.py"]
        process.currentDirectoryURL = root
        var environment = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        environment["PATH"] = "\(root.path)/.venv/bin:\(home)/.local/bin:/Applications/Gemini.app/Contents/Helpers:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        environment["PYTHONUNBUFFERED"] = "1"
        process.environment = environment
        let logs = root.appendingPathComponent("data/desktop-server.log")
        // Keep one previous log. The file is appended to on every launch and had grown to 22 MB.
        if let size = (try? FileManager.default.attributesOfItem(atPath: logs.path))?[.size] as? NSNumber,
           size.intValue > 5_000_000 {
            let previous = root.appendingPathComponent("data/desktop-server.log.1")
            try? FileManager.default.removeItem(at: previous)
            try? FileManager.default.moveItem(at: logs, to: previous)
        }
        if !FileManager.default.fileExists(atPath: logs.path) { FileManager.default.createFile(atPath: logs.path, contents: nil) }
        logHandle = try FileHandle(forWritingTo: logs); try logHandle?.seekToEnd()
        process.standardOutput = logHandle; process.standardError = logHandle; process.standardInput = FileHandle.nullDevice
        try process.run(); server = process
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let navigation, navigation === openingNavigation else { return }
        // didFinish can precede the first paint. Allow a full paint between two frames.
        // A background window can throttle frame callbacks, so bound the wait.
        webView.callAsyncJavaScript("""
            await new Promise(resolve => {
                const fallback = setTimeout(resolve, 750);
                requestAnimationFrame(() => requestAnimationFrame(() => {
                    clearTimeout(fallback);
                    resolve();
                }));
            });
            return true;
            """, arguments: [:], in: nil, in: .defaultClient) { [weak self] result in
            guard let self, self.openingNavigation === navigation else { return }
            if case .failure = result {
                self.fail("콘솔 표시를 확인하지 못했어요. ⌘R로 다시 연결해 주세요.")
                return
            }
            self.openingNavigation = nil
            self.loadingCover.isHidden = true
        }
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard let navigation, navigation === openingNavigation else { return }
        fail("연결 오류: \(error.localizedDescription)\n보기 → 콘솔 다시 연결을 선택하세요.")
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        guard let navigation, navigation === openingNavigation else { return }
        fail("콘솔을 불러오지 못했어요. ⌘R로 다시 연결해 주세요.\n\(error.localizedDescription)")
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        fail("콘솔 표시가 중단됐어요. ⌘R로 다시 연결해 주세요.")
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if local(navigationAction.request.url) { decisionHandler(.allow) }
        else {
            if navigationAction.navigationType == .linkActivated, let url = navigationAction.request.url, ["https", "http"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
            decisionHandler(.cancel)
        }
    }
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, local(message.frameInfo.request.url) else { return }
        if message.name == "hanginisShell" {
            guard let body = message.body as? [String: Any], let type = body["type"] as? String else { return }
            if type == "clearEnabled" { clearEnabled = body["enabled"] as? Bool ?? false }
            if type == "resetWindow" { resetWindowFrame() }
            return
        }
        guard let id = message.body as? Int else { return }
        chooseFolder { path in
            let encoded = String(data: try! JSONSerialization.data(withJSONObject: [id, path]), encoding: .utf8)!
            self.web.evaluateJavaScript("window.directorFolderResult(...\(encoded))", completionHandler: nil)
        }
    }
    func chooseFolder(completion: @escaping (String) -> Void) {
        guard !pickerOpen else { completion(""); return }
        pickerOpen = true
        let panel = NSOpenPanel(); panel.title = "작업할 프로젝트 폴더 선택"
        panel.canChooseFiles = false; panel.canChooseDirectories = true; panel.allowsMultipleSelection = false; panel.canCreateDirectories = true
        panel.beginSheetModal(for: window) { response in
            self.pickerOpen = false
            completion(response == .OK ? panel.url?.path ?? "" : "")
        }
    }
    @objc func selectProject() {
        guard local(web.url), !starting else { return }
        chooseFolder { path in
            guard !path.isEmpty else { return }
            let encoded = String(data: try! JSONSerialization.data(withJSONObject: [path]), encoding: .utf8)!
            self.web.evaluateJavaScript("fetch('/project',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json'},body:new URLSearchParams({path:\(encoded)[0]}).toString()}).then(r=>r.json()).then(r=>{if(r.ok)location.reload();else if(window.HanginIs)window.HanginIs.showError({kind:'warn',what:'이 폴더는 프로젝트로 고를 수 없습니다.',why:r.message||'허용된 폴더 밖이거나 git 프로젝트가 아닙니다.',how:'config.local.yaml의 허용 폴더 아래에서 다른 폴더를 골라 주세요.'});else alert(r.message||'프로젝트를 고르지 못했습니다. 다른 폴더를 골라 주세요.');})", completionHandler: nil)
        }
    }
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert(); alert.messageText = message; alert.addButton(withTitle: "확인")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert(); alert.messageText = message; alert.addButton(withTitle: "확인"); alert.addButton(withTitle: "취소")
        alert.beginSheetModal(for: window) { response in completionHandler(response == .alertFirstButtonReturn) }
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool { NSApp.terminate(nil); return false }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { window.makeKeyAndOrderFront(nil); return true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if closing { return .terminateNow }
        let alert = NSAlert(); alert.messageText = "AI Dev Director를 종료할까요?"
        alert.informativeText = "백그라운드 계속 실행은 창만 닫고 서버와 작업을 유지합니다. 작업 중지 후 종료는 진행 중인 미션을 멈추고 서버도 종료합니다."
        alert.addButton(withTitle: "백그라운드 계속 실행"); alert.addButton(withTitle: "작업 중지 후 종료"); alert.addButton(withTitle: "취소")
        let answer = alert.runModal()
        if answer == .alertFirstButtonReturn { return .terminateNow }
        if answer != .alertSecondButtonReturn { return .terminateCancel }
        stopServer()
        return .terminateLater
    }
    enum PostResult { case ok, unreachable, failed }
    /// .unreachable: nothing is listening on the port (the server is already down, e.g. stopped with the console's
    /// 시스템 중지 button), as opposed to a server that answered with an error or did not answer in time.
    func post(_ path: String, completion: @escaping (PostResult) -> Void) {
        guard let token = bridgeToken() else { completion(.failed); return }
        var request = URLRequest(url: base.appendingPathComponent(path)); request.httpMethod = "POST"; request.timeoutInterval = 20
        request.setValue(token, forHTTPHeaderField: "X-Solomon-Bridge")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type"); request.httpBody = Data("{}".utf8)
        URLSession.shared.dataTask(with: request) { _, response, error in
            if (response as? HTTPURLResponse)?.statusCode == 200 { completion(.ok); return }
            let down: [URLError.Code] = [.cannotConnectToHost, .networkConnectionLost, .cannotFindHost, .notConnectedToInternet]
            if response == nil, let code = (error as? URLError)?.code, down.contains(code) { completion(.unreachable); return }
            completion(.failed)
        }.resume()
    }
    func stopServer() {
        post("ops/missions/stop") { result in
            if result == .unreachable { DispatchQueue.main.async { self.finishQuit() }; return }     // already stopped
            guard result == .ok else { DispatchQueue.main.async { self.fail("작업 중지를 확인하지 못했습니다. 콘솔에서 상태를 확인해 주세요."); NSApp.reply(toApplicationShouldTerminate: false) }; return }
            self.post("ops/shutdown") { stopped in DispatchQueue.main.async {
                // the server may close the connection while shutting down: unreachable counts as stopped
                if stopped == .failed { self.fail("서버 종료를 확인하지 못했습니다."); NSApp.reply(toApplicationShouldTerminate: false); return }
                self.finishQuit()
            }}
        }
    }
    func finishQuit() {
        closing = true
        NSApp.reply(toApplicationShouldTerminate: true)
    }
}
let app = NSApplication.shared
let delegate = DirectorApp()
app.delegate = delegate
app.run()
