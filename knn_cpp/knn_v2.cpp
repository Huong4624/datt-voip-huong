// C++17 inference with float32 distances and deterministic ties.
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iostream>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

std::vector<double> parse_csv_values(const std::string& line) {
    std::vector<double> values;
    std::stringstream input(line);
    std::string cell;
    while (std::getline(input, cell, ',')) {
        if (cell.empty()) {
            values.push_back(std::numeric_limits<double>::quiet_NaN());
            continue;
        }
        std::size_t consumed = 0;
        double value = std::stod(cell, &consumed);
        if (cell.find_first_not_of(" \r\t", consumed) != std::string::npos) {
            throw std::runtime_error("Invalid numeric CSV field");
        }
        values.push_back(value);
    }
    return values;
}

struct Model {
    std::vector<double> mean;
    std::vector<double> scale;
    std::size_t k = 1;
    std::vector<std::array<float,3>> features;
    std::vector<int> labels;
};

void add_training_row(Model& model, const std::vector<double>& row) {
    if (row.size() != 4 || !std::isfinite(row[3]) || row[3] < 0 || row[3] > 2 || row[3] != std::floor(row[3])) {
        throw std::runtime_error("Invalid training row or label");
    }
    std::array<float,3> example{};
    for (std::size_t j = 0; j < example.size(); ++j) {
        example[j] = static_cast<float>(row[j]);
        if (!std::isfinite(example[j])) throw std::runtime_error("Invalid training value");
    }
    model.features.push_back(example);
    model.labels.push_back(static_cast<int>(row[3]));
}

Model read_model(std::istream& input) {
    Model model;
    std::string line;
    std::getline(input,line);
    model.mean = parse_csv_values(line);
    std::getline(input,line);
    model.scale = parse_csv_values(line);
    if (model.mean.size() != 3 || model.scale.size() != 3) throw std::runtime_error("Invalid scaler length");
    for (std::size_t j = 0; j < 3; ++j) {
        if (!std::isfinite(model.mean[j]) || !std::isfinite(model.scale[j]) || model.scale[j] <= 0) {
            throw std::runtime_error("Invalid scaler value");
        }
    }
    if (std::getline(input,line)) {
        auto row = parse_csv_values(line);
        // Day27 V1 places the first training row on line three.
        if (row.size() == 1) {
            double k = row[0];
            if (!std::isfinite(k) || k < 1 || k > 100000 || k != std::floor(k)) throw std::runtime_error("Invalid k");
            model.k = static_cast<std::size_t>(k);
        } else {
            add_training_row(model,row);
        }
    }
    while (std::getline(input,line)) {
        if (line.find_first_not_of(" \r\t") == std::string::npos) continue;
        add_training_row(model,parse_csv_values(line));
    }
    if (model.features.size() < model.k) throw std::runtime_error("Too few training rows");
    return model;
}

std::string predict(const Model& model, const std::vector<double>& raw) {
    if (raw.size() != 3) return "UNKNOWN";
    std::array<float,3> scaled{};
    for (std::size_t j = 0; j < scaled.size(); ++j) {
        if (!std::isfinite(raw[j]) || raw[j] < 0) return "UNKNOWN";
        scaled[j] = static_cast<float>((raw[j]-model.mean[j])/model.scale[j]);
        if (!std::isfinite(scaled[j])) return "UNKNOWN";
    }
    std::vector<std::pair<float,std::size_t>> distances;
    distances.reserve(model.features.size());
    for (std::size_t i = 0; i < model.features.size(); ++i) {
        const auto& row = model.features[i];
        float a = row[0]-scaled[0];
        float b = row[1]-scaled[1];
        float c = row[2]-scaled[2];
        distances.emplace_back((a*a + b*b) + c*c,i);
    }
    std::partial_sort(distances.begin(),distances.begin()+model.k,distances.end());
    std::array<int,3> votes{};
    for (std::size_t i = 0; i < model.k; ++i) ++votes[model.labels[distances[i].second]];
    const std::array<std::string,3> names{"GOOD","MEDIUM","BAD"};
    return names[static_cast<std::size_t>(std::max_element(votes.begin(),votes.end())-votes.begin())];
}

int main(int argc, char** argv) {
    try {
        if (argc != 3) {
            std::cerr << "Usage: knn_v2 model.csv features.csv\n";
            return 2;
        }
        std::ifstream model_source(argv[1]);
        std::ifstream samples(argv[2]);
        if (!model_source || !samples) throw std::runtime_error("Cannot open input");
        Model model = read_model(model_source);
        std::cout << "prediction\n";
        std::string line;
        while (std::getline(samples,line)) {
            if (line.compare(0,3,"\xef\xbb\xbf") == 0) line.erase(0,3);
            if (line.find_first_not_of(" \r\t") == std::string::npos || line.rfind("observed_loss_pct,",0) == 0) continue;
            try {
                std::string label = predict(model,parse_csv_values(line));
                std::cout << label << '\n';
            } catch (const std::invalid_argument&) {
                std::cout << "UNKNOWN\n";
            } catch (const std::out_of_range&) {
                std::cout << "UNKNOWN\n";
            }
        }
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
