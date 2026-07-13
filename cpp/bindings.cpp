#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cstdint>
#include <string>

#include "book.hpp"
#include "engine.hpp"
#include "itch.hpp"

namespace py = pybind11;
using namespace itchlob;

PYBIND11_MODULE(_native, m) {
    py::enum_<Side>(m, "Side")
        .value("BUY", Side::Buy)
        .value("SELL", Side::Sell);

    py::enum_<OrderType>(m, "OrderType")
        .value("LIMIT", OrderType::Limit)
        .value("MARKET", OrderType::Market)
        .value("IOC", OrderType::Ioc)
        .value("FOK", OrderType::Fok);

    py::class_<Engine>(m, "Engine")
        .def(py::init<int64_t, int64_t, int64_t>(), py::arg("min_price"),
             py::arg("max_price"), py::arg("tick"))
        .def("submit", &Engine::submit, py::arg("order_id"), py::arg("side"),
             py::arg("price"), py::arg("quantity"),
             py::arg("order_type") = OrderType::Limit)
        .def("cancel", &Engine::cancel, py::arg("order_id"))
        .def("best_bid", &Engine::best_bid)
        .def("best_ask", &Engine::best_ask)
        .def("level_volume", &Engine::level_volume, py::arg("side"),
             py::arg("price"))
        .def("fill_count", &Engine::fill_count)
        .def("open_orders", &Engine::open_orders)
        .def("fills", [](const Engine& e) {
            py::list out;
            for (const Fill& f : e.fills())
                out.append(py::make_tuple(f.taker_id, f.maker_id, f.price,
                                          f.quantity, f.seq));
            return out;
        });

    py::class_<Book>(m, "Book")
        .def(py::init<std::string>(), py::arg("stock"))
        .def("apply",
             [](Book& b, py::bytes data) {
                 std::string_view buf = data;
                 size_t messages = 0;
                 BookFeed feed{b};
                 const size_t consumed =
                     parse(reinterpret_cast<const uint8_t*>(buf.data()),
                           buf.size(), feed, &messages);
                 if (consumed != buf.size())
                     throw py::value_error("truncated ITCH frame in buffer");
                 return messages;
             },
             py::arg("data"))
        .def("best_bid", &Book::best_bid)
        .def("best_ask", &Book::best_ask)
        .def("spread", &Book::spread)
        .def("depth",
             [](const Book& b, size_t n) {
                 py::dict out;
                 out["bids"] = b.bid_depth(n);
                 out["asks"] = b.ask_depth(n);
                 return out;
             },
             py::arg("n") = 5)
        .def("open_orders", &Book::open_orders)
        .def_property_readonly("executed_volume", &Book::executed_volume);
}
