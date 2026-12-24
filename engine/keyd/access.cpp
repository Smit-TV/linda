#include "access.hpp"
#include <cerrno>
#include <stdexcept>
#include <sys/eventfd.h>

namespace keyd {
Access::Access() : wake(eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC)) {
	if (!wake) {
		throw std::runtime_error("eventfd");
	}
}
void Access::confirm(const AccessValue &confirmed, Time now) {
	std::lock_guard lock(mutex);
	value = confirmed;
	expires = now + ACCESS_LIFETIME;
}
void Access::withdraw() {
	{
		std::lock_guard lock(mutex);
		value.reset();
		ended = true;
	}
	while (eventfd_write(fd(), 1) < 0 && errno == EINTR) {
	}
}
bool Access::take(const AccessValue &asked, Time now) {
	std::lock_guard lock(mutex);
	if (!value || now >= expires) {
		value.reset();
		return false;
	}
	// Every byte is compared, so that the time taken tells a guesser nothing.
	uint8_t different = 0;
	for (size_t i = 0; i < asked.size(); ++i) {
		different |= asked[i] ^ (*value)[i];
	}
	if (different) {
		return false;
	}
	value.reset();
	return true;
}
bool Access::takeEnded() {
	eventfd_t counter;
	while (eventfd_read(fd(), &counter) < 0 && errno == EINTR) {
	}
	std::lock_guard lock(mutex);
	return std::exchange(ended, false);
}
} // namespace keyd
