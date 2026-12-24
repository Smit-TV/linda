#pragma once
#include "common.hpp"
#include "protocol.hpp"
#include <mutex>
#include <optional>

// Tells another service of the desktop, over the system bus, whether a value
// was confirmed by the client this helper is capturing for. It says nothing
// else about the client, and never which program it is: the helper does not
// know that.
namespace keyd {
class Access {
	Fd wake;
	std::mutex mutex;
	std::optional<AccessValue> value;
	Time expires{};
	bool ended = false;

  public:
	Access();
	int fd() const { return wake.get(); }
	/// The capturing client confirms a value, in place of the last one. On the
	/// poll thread.
	void confirm(const AccessValue &confirmed, Time now);
	/// Capture has ended: nothing confirmed before counts any longer. On the poll
	/// thread.
	void withdraw();
	/// Whether the value is the one confirmed, which is then used up. On the bus
	/// thread. A wrong guess leaves it, so that no other caller can spoil it.
	bool take(const AccessValue &asked, Time now);
	/// Whether capture has ended since this was last asked. On the bus thread.
	bool takeEnded();
};
/// Owns ACCESS_NAME on the system bus and answers there for as long as the
/// process lives.
void serveAccess(Access &access);
} // namespace keyd
