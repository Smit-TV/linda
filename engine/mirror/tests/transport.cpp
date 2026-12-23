#include "check.hpp"
#include "../local.hpp"

#include <thread>
#include <future>
#include <gio/gunixsocketaddress.h>
#include <unistd.h>

namespace checks {
using namespace mirror::detail;
namespace {
discovery::Peer self() {
	return {static_cast<uint32_t>(getpid()), getuid()};
}

struct Listener {
	Object<GSocketListener> listener = own(g_socket_listener_new());
	std::string name;
	explicit Listener(std::string socketName = {}) {
		static unsigned next;
		name = socketName.empty() ? "mirror-test-" + std::to_string(++next) : socketName;
		auto address =
			own(g_unix_socket_address_new_with_type(name.c_str(), -1, G_UNIX_SOCKET_ADDRESS_ABSTRACT));
		CHECK(g_socket_listener_add_address(listener.get(), address.get(), G_SOCKET_TYPE_STREAM,
			G_SOCKET_PROTOCOL_DEFAULT, nullptr, nullptr, nullptr));
	}
	std::string address() const { return "unix:abstract=" + name; }
	Object<GSocketConnection> accept() {
		auto conn = own(g_socket_listener_accept(listener.get(), nullptr, nullptr, nullptr));
		CHECK(conn);
		return conn;
	}
};

GDBusMessage* receive(GDBusConnection* conn, GDBusMessage* call, gboolean incoming, gpointer data) noexcept {
	if (incoming && g_dbus_message_get_message_type(call) == G_DBUS_MESSAGE_TYPE_METHOD_CALL) {
		try {
			(*static_cast<Server*>(data))(conn, call);
		} catch (...) {
			std::abort();
		}
		g_object_unref(call);
		return nullptr;
	}
	return call;
}

Connection makePeer(Server serve, Connection& server) {
	Listener listener;
	auto future = std::async(std::launch::async, [&] {
		auto stream = listener.accept();
		auto flags = static_cast<GDBusConnectionFlags>(
			G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_SERVER | G_DBUS_CONNECTION_FLAGS_DELAY_MESSAGE_PROCESSING);
		std::unique_ptr<char, decltype(&g_free)> guid(g_dbus_generate_guid(), g_free);
		auto* raw = g_dbus_connection_new_sync(
			G_IO_STREAM(stream.get()), guid.get(), flags, nullptr, nullptr, nullptr);
		CHECK(raw);
		Connection conn(raw, g_object_unref);
		g_dbus_connection_add_filter(raw, receive, new Server(std::move(serve)),
			[](gpointer data) { delete static_cast<Server*>(data); });
		g_dbus_connection_start_message_processing(raw);
		return conn;
	});
	auto conn = discovery::connectP2p(listener.address(), self(), {1s, 3s});
	server = future.get();
	return conn;
}

void security() {
	using namespace discovery;
	CHECK(unixAddress("unix:path=/run/user/1000/at-spi/bus_0").name == "/run/user/1000/at-spi/bus_0");
	CHECK(unixAddress("unix:path=/tmp/dbus-x%2cy,guid=0123456789abcdef0123456789abcdef").name ==
		  "/tmp/dbus-x,y");
	CHECK(unixAddress("unix:abstract=/tmp/dbus-ABC").abstract);
	for (auto bad :
		{"tcp:host=127.0.0.1,port=4000", "nonce-tcp:host=127.0.0.1,port=4000,noncefile=/etc/passwd",
			"unix:dir=/tmp", "unix:tmpdir=/tmp", "unix:runtime=yes", "unixexec:path=/bin/sh",
			"autolaunch:", "", "nonsense", "unix:path=/tmp/a;unix:path=/tmp/b", "unix:path=/tmp/x%00y",
			"unix:abstract=x,path=/x", "unix:path=/x,guid=short", "unix:path=%zz"}) {
		fails(FailureKind::Refused, [&] { connectBus(bad, {}); });
		fails(FailureKind::Refused, [&] { connectP2p(bad, self(), {}); });
	}
	for (auto other : {Peer{self().pid + 1, self().uid}, Peer{self().pid, self().uid + 1}}) {
		Listener listener;
		fails(FailureKind::Refused, [&] { connectP2p(listener.address(), other, {}); });
		auto incoming = listener.accept();
		char byte;
		auto socket = g_socket_connection_get_socket(incoming.get());
		g_socket_set_timeout(socket, 1);
		CHECK(g_socket_receive(socket, &byte, 1, nullptr, nullptr) == 0);
	}
	for (bool bus : {false, true}) {
		Listener listener;
		auto start = std::chrono::steady_clock::now();
		fails(FailureKind::Timeout, [&] {
			if (bus)
				connectBus(listener.address(), {30s, 200ms});
			else
				connectP2p(listener.address(), self(), {30s, 200ms});
		});
		CHECK(std::chrono::steady_clock::now() - start < 3s);
	}
	Listener listener;
	Cancellation cancel;
	auto start = std::chrono::steady_clock::now();
	std::jthread stop([&] {
		std::this_thread::sleep_for(50ms);
		cancel.cancel();
	});
	fails(FailureKind::Cancelled, [&] { connectP2p(listener.address(), self(), {30s, 30s}, cancel.token); });
	CHECK(std::chrono::steady_clock::now() - start < 2s);
}

// A server can complete authentication but never answer Hello. The
// discovery deadline covers this wait as well as the initial socket.
void silentBus() {
	Listener listener;
	auto server = std::async(std::launch::async, [&] {
		auto stream = listener.accept();
		auto flags = static_cast<GDBusConnectionFlags>(
			G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_SERVER | G_DBUS_CONNECTION_FLAGS_DELAY_MESSAGE_PROCESSING);
		std::unique_ptr<char, decltype(&g_free)> guid(g_dbus_generate_guid(), g_free);
		auto* raw = g_dbus_connection_new_sync(
			G_IO_STREAM(stream.get()), guid.get(), flags, nullptr, nullptr, nullptr);
		CHECK(raw);
		return Connection(raw, g_object_unref);
	});
	auto start = std::chrono::steady_clock::now();
	fails(FailureKind::Timeout, [&] { discovery::connectBus(listener.address(), {30s, 300ms}); });
	CHECK(std::chrono::steady_clock::now() - start < 3s);
	CHECK(server.get());
}

void pipeline() {
	Fake successful([held = std::vector<std::shared_ptr<GDBusMessage>>{}](auto* conn, auto* call) mutable {
		const char* name;
		g_variant_get(g_dbus_message_get_body(call), "(&s)", &name);
		CHECK(std::string_view(name) == ":1.42");
		held.emplace_back(G_DBUS_MESSAGE(g_object_ref(call)), g_object_unref);
		if (held.size() == 2) {
			for (const auto& message : held) {
				std::string_view member = g_dbus_message_get_member(message.get());
				uint32_t n = member == "GetConnectionUnixProcessID" ? 4242 : 1000;
				respond(conn, message.get(), g_variant_new("(u)", n));
			}
			held.clear();
		}
	});
	CHECK(app::owner(successful.connection, ":1.42") == discovery::Peer{4242, 1000});
	Fake failed(
		[](auto* conn, auto* call) {
			if (std::string_view(g_dbus_message_get_member(call)) == "GetConnectionUnixProcessID")
				reject(conn, call, "org.freedesktop.DBus.Error.NameHasNoOwner");
		},
		5s);
	g_object_set_data(G_OBJECT(failed.connection.get()), TIMEOUT_KEY, GINT_TO_POINTER(5000));
	auto start = std::chrono::steady_clock::now();
	fails(FailureKind::ErrorReply, [&] { app::owner(failed.connection, ":1.43"); });
	CHECK(std::chrono::steady_clock::now() - start < 1s);
}

void methodCalls() {
	Fake f(
		[](auto* conn, auto* call) {
			std::string_view method = g_dbus_message_get_member(call);
			if (method == "GetRole")
				respond(conn, call, g_variant_new("(u)", 95u));
			else if (method == "Removed")
				reject(conn, call, "org.freedesktop.DBus.Error.UnknownObject");
			else if (method == "Missing")
				reject(conn, call, "org.freedesktop.DBus.Error.UnknownMethod");
			else if (method == "Failed")
				reject(conn, call, "org.example.Custom");
		},
		200ms);
	f.client.measureReplyBytes();
	auto call = [&](auto name) { return f.client.call(ROOT_PATH, IFACE_ACCESSIBLE, name); };
	CHECK(decode::role(call("GetRole").body.get()) == ROLE_DOCUMENT_WEB);
	CHECK(f.client.counters().replyBytes > 16);
	CHECK(call("Removed").isGone());
	auto missing = call("Missing");
	CHECK(missing.isUnknownMethod() && !missing.isGone());
	CHECK(!missing.failure.worthRetrying());
	CHECK(call("GetState").isTimeout());
	CHECK(f.client.counters().calls == 4 && f.client.counters().timeouts == 1 &&
		  f.client.counters().errors == 3);
	CHECK(!f.client.lost());
	try {
		f.client.request("/o", IFACE_ACCESSIBLE, "Failed");
		CHECK(false);
	} catch (const Error& e) {
		CHECK(std::string(e.what()) ==
			  "org.a11y.atspi.Accessible.Failed on /o of :1.7: org.example.Custom: detail");
	}
	Context context;
	Cancellation cancel;
	int pending = 0;
	auto async = [&](const char* path, FailureKind kind) {
		++pending;
		f.client.callAsync(
			path, IFACE_ACCESSIBLE, "GetState", nullptr,
			[&, kind](Reply reply) {
				if (reply.failure.kind != kind) std::abort();
				--pending;
			},
			cancel.token, 20s);
	};
	async("invalid", FailureKind::NotMade);
	async("/o", FailureKind::Cancelled);
	cancel.cancel();
	CHECK(pending == 2);
	while (pending)
		context.iterate();
	CHECK(!f.client.lost());
	CHECK(g_dbus_connection_close_sync(f.server.get(), nullptr, nullptr));
	auto start = std::chrono::steady_clock::now();
	CHECK(f.client.call("/o", IFACE_ACCESSIBLE, "GetState", nullptr, nullptr, 10s).isConnectionLost());
	CHECK(f.client.lost() && std::chrono::steady_clock::now() - start < 2s);
}

} // namespace

Fake::Fake(Server serve, Milliseconds limit)
	: connection(makePeer(std::move(serve), server)), client(Client::p2p(connection, APP, limit)) {}
void respond(GDBusConnection* conn, GDBusMessage* call, GVariant* body) {
	auto response = own(g_dbus_message_new_method_reply(call));
	if (body) g_dbus_message_set_body(response.get(), body);
	g_dbus_connection_send_message(conn, response.get(), G_DBUS_SEND_MESSAGE_FLAGS_NONE, nullptr, nullptr);
}
void reject(GDBusConnection* conn, GDBusMessage* call, const char* name) {
	auto response = own(g_dbus_message_new_method_error_literal(call, name, "detail"));
	g_dbus_connection_send_message(conn, response.get(), G_DBUS_SEND_MESSAGE_FLAGS_NONE, nullptr, nullptr);
}

void checkTransport() {
	security();
	silentBus();
	pipeline();
	methodCalls();
	Listener x("/tmp/.X11-unix/X42");
	fails(FailureKind::Timeout, [] { x11::rootProperty(":42", 200ms, nullptr); });
	fails(FailureKind::Refused, [] { x11::rootProperty("elsewhere:0", 200ms, nullptr); });
	auto address = discovery::findBusAddress({3s, 3s});
	if (!std::getenv("WAYLAND_DISPLAY")) {
		CHECK(address.source == discovery::Source::X11RootProperty);
		CHECK(address.refused.empty());
		auto session = discovery::connectBus(std::getenv("DBUS_SESSION_BUS_ADDRESS"), {3s, 3s});
		auto info = Client::bus(session, "org.a11y.Bus");
		CHECK(decode::string(info.request("/org/a11y/bus", "org.a11y.Bus", "GetAddress").get()) ==
			  address.address);
	}
	auto conn = discovery::connectBus(address.address, {3s, 3s});
	CHECK(app::owner(conn, g_dbus_connection_get_unique_name(conn.get())) == self());
}
} // namespace checks
