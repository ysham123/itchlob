PYTHON   ?= python3
CXX      ?= c++
CXXFLAGS ?= -O3 -std=c++20 -Wall -Wextra -fvisibility=hidden

EXT_SUFFIX := $(shell $(PYTHON) -c "import sysconfig; print(sysconfig.get_config_var('EXT_SUFFIX'))")
PY_INCLUDES := $(shell $(PYTHON) -m pybind11 --includes)
MODULE := ../src/itchlob/_native$(EXT_SUFFIX)

MODULE_LDFLAGS := -shared
ifeq ($(shell uname -s), Darwin)
MODULE_LDFLAGS += -undefined dynamic_lookup
endif

HEADERS := itch.hpp book.hpp engine.hpp

all: $(MODULE) itch_replay

$(MODULE): bindings.cpp $(HEADERS)
	$(CXX) $(CXXFLAGS) -fPIC $(PY_INCLUDES) $(MODULE_LDFLAGS) bindings.cpp -o $@

itch_replay: replay.cpp $(HEADERS)
	$(CXX) $(CXXFLAGS) replay.cpp -lz -o $@

clean:
	rm -f ../src/itchlob/_native*.so itch_replay

.PHONY: all clean
