// nanoMuse: an audible ping for this account. The relay stores it and sends
// `ping_alert` on the hub; this phone plays a sound, posts a notification, and
// acknowledges the ping when the person dismisses it.

import AudioToolbox
import Foundation
import UIKit
import UserNotifications

@MainActor
enum NanoMusePing {
    private static var showing = Set<String>()

    static func show(_ frame: [String: Any]) {
        let id = frame["id"] as? String ?? ""
        guard !id.isEmpty, showing.insert(id).inserted else { return }
        let title = ((frame["title"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)).flatMap { $0.isEmpty ? nil : $0 }
            ?? AppLocalized("Ping")
        let body = ((frame["message"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)).flatMap { $0.isEmpty ? nil : $0 }
            ?? AppLocalized("Someone is trying to reach you.")
        AudioServicesPlayAlertSound(SystemSoundID(1005))
        AudioServicesPlaySystemSound(kSystemSoundID_Vibrate)
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        if #available(iOS 15.0, *) { content.interruptionLevel = .timeSensitive }
        let request = UNNotificationRequest(identifier: "hearth.ping.\(id)", content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
        present(id: id, title: title, body: body)
    }

    static func heardAck(_ id: String) {
        showing.remove(id)
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ["hearth.ping.\(id)"])
        if let top = topController(), top is PingAlertController, (top as? PingAlertController)?.pingId == id {
            top.dismiss(animated: true)
        }
    }

    static func catchUp() {
        guard let token = NanoMuseCloud.apiKey else { return }
        Task {
            guard let reply = try? await NanoMuseCloud.call("GET", "/v1/pings?unacked=true", body: nil, token: token),
                  let rows = reply["pings"] as? [[String: Any]] else { return }
            for row in rows.reversed() { show(row) }
        }
    }

    static func acknowledge(_ id: String) {
        showing.remove(id)
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ["hearth.ping.\(id)"])
        guard let token = NanoMuseCloud.apiKey else { return }
        Task { _ = try? await NanoMuseCloud.call("POST", "/v1/pings/\(id)/ack", body: [:], token: token) }
    }

    private static func present(id: String, title: String, body: String) {
        guard let top = topController() else { return }
        if top is PingAlertController { return }
        let page = PingAlertController(pingId: id, titleText: title, bodyText: body)
        page.modalPresentationStyle = .fullScreen
        top.present(page, animated: true)
    }

    private static func topController() -> UIViewController? {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
        var top = scene?.windows.first(where: \.isKeyWindow)?.rootViewController
        while let shown = top?.presentedViewController { top = shown }
        return top
    }
}

final class PingAlertController: UIViewController {
    let pingId: String
    private let titleText: String
    private let bodyText: String

    init(pingId: String, titleText: String, bodyText: String) {
        self.pingId = pingId
        self.titleText = titleText
        self.bodyText = bodyText
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { nil }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 0.55, green: 0.11, blue: 0.09, alpha: 1)
        let title = UILabel()
        title.text = titleText
        title.textColor = .white
        title.font = .systemFont(ofSize: 28, weight: .bold)
        title.textAlignment = .center
        title.numberOfLines = 0
        let body = UILabel()
        body.text = bodyText
        body.textColor = .white
        body.font = .systemFont(ofSize: 22)
        body.textAlignment = .center
        body.numberOfLines = 0
        let dismiss = UIButton(type: .system)
        dismiss.setTitle(AppLocalized("I heard it"), for: .normal)
        dismiss.setTitleColor(UIColor(red: 0.55, green: 0.11, blue: 0.09, alpha: 1), for: .normal)
        dismiss.backgroundColor = .white
        dismiss.layer.cornerRadius = 12
        dismiss.addTarget(self, action: #selector(acked), for: .touchUpInside)
        let stack = UIStackView(arrangedSubviews: [title, body, dismiss])
        stack.axis = .vertical
        stack.spacing = 24
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 32),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -32),
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            dismiss.heightAnchor.constraint(equalToConstant: 48),
        ])
    }

    @objc private func acked() {
        NanoMusePing.acknowledge(pingId)
        dismiss(animated: true)
    }
}
