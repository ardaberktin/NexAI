import Foundation

@MainActor
extension AppPrivacy {
    func resolve(_ item: PrivateAnswer, model: Controller) async {
        struct Resolution: Encodable {
            let id: String
            let latitude: Double?
            let longitude: Double?
        }
        guard unlocked, connected, resolvingRequest == nil, let api = activeAPI else { return }
        let opening = generation
        resolvingRequest = item.id
        error = nil
        defer { if generation == opening { resolvingRequest = nil } }
        do {
            let location = item.needsLocation ? await WeatherLocationResult.current(for: item.id) : nil
            guard generation == opening, unlocked, api.workspaceToken != nil else { return }
            let request = Resolution(id: item.id, latitude: location?.latitude, longitude: location?.longitude)
            let _: [String: Bool] = try await api.send("/v1/privacy/resolve", body: request, timeout: NexAPI.chatTimeout)
            guard generation == opening else { return }
            try await refresh(model)
            if let alert = items.first(where: { $0.id == item.id })?.clockAlert {
                Task { await ClockNotifications.enable(for: alert, using: model) }
            }
        } catch { if generation == opening, unlocked { self.error = error.localizedDescription } }
    }

    func dismiss(_ item: PrivateAnswer, model: Controller) async {
        do {
            let _: [String: Bool] = try await model.connection().send("/v1/privacy/dismiss", body: ["id": item.id])
            try await refresh(model)
        } catch { if unlocked { self.error = error.localizedDescription } }
    }

    func observeInbox(_ model: Controller) async {
        guard connected else { return }
        while !Task.isCancelled {
            do {
                try await refresh(model)
            } catch NexError.api(403, _) {
                lock()
                return
            } catch NexError.api(401, _) {
                await model.signOut(revoke: false)
                return
            } catch {
                if !Task.isCancelled { self.error = error.localizedDescription }
            }
            do { try await Task.sleep(for: .seconds(3)) } catch { return }
        }
    }

    func refresh(_ model: Controller) async throws {
        struct Inbox: Decodable {
            let items: [PrivateAnswer]
            let avatar: AvatarSnapshot?
        }
        let opening = generation
        guard unlocked, connected, let api = activeAPI else { return }
        inboxFetch += 1
        let fetch = inboxFetch
        let result: Inbox
        let query = [URLQueryItem(name: "threads", value: "1"),
                     URLQueryItem(name: "failures", value: "1"),
                     URLQueryItem(name: "avatar_revision", value: String(model.picture.revision))]
        do { result = try await api.get("/v1/privacy/inbox", query: query) }
        catch {
            guard !Task.isCancelled, opening == generation, fetch == inboxFetch else { return }
            throw error
        }
        guard !Task.isCancelled, opening == generation, fetch == inboxFetch, unlocked else { return }
        if error != nil { error = nil }
        if let avatar = result.avatar { model.picture.apply(avatar) }
        if items != result.items { items = result.items }
        #if os(macOS)
        if screenWork == nil, let work = items.first(where: { $0.state == "screen" }) {
            screenWork = work.id
            defer { if opening == generation { screenWork = nil } }
            let answer: String
            if model.screenSharing.isSharing {
                answer = try await model.screenSharing.answer(work.question, language: model.language.rawValue, spoken: false).text
            } else {
                answer = "Start sharing your Mac screen and ask again."
            }
            guard opening == generation, unlocked else { return }
            let _: [String: Bool] = try await api.send("/v1/privacy/screen", body: ["id": work.id, "answer": answer])
        }
        #endif
    }
}
