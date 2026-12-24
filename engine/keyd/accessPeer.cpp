// The real server, core and bus service with a synthetic keyboard, for
// tests/linux/test_gnomeShellAccess.py. usage: keyd-access-peer SOCKET, with
// the bus to serve on in DBUS_SYSTEM_BUS_ADDRESS. Each line on standard input
// is an event: "away" and "front" switch the session, "quit" ends it.
#include "access.hpp"
#include "server.hpp"
#include "test.hpp"
#include <csignal>
#include <dbus/dbus.h>
#include <iostream>
#include <thread>

int main(int argc, char **argv) {
	using namespace keyd;
	if (argc != 2 || !dbus_threads_init_default()) {
		return 2;
	}
	signal(SIGPIPE, SIG_IGN);
	test::MockDevices devices;
	devices.plug();
	Notices notices;
	Progress progress;
	Access access;
	Admitter admission(notices, [](Peer, const Process &) -> Admission { return "2"; });
	Server server(devices, listener(argv[1], false), notices, admission, progress, {}, &access);
	notices.post(test::front());
	std::thread(serveAccess, std::ref(access)).detach();
	std::thread([&] {
		std::string line;
		while (std::getline(std::cin, line) && line != "quit") {
			notices.post(line == "away" ? test::front("3", 1001, 3) : test::front());
			std::cout << "done" << std::endl;
		}
		_exit(0);
	}).detach();
	std::cout << "ready" << std::endl;
	server.run();
}
