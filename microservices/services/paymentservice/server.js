// Copyright 2018 Google LLC
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

const path = require('path');
const grpc = require('@grpc/grpc-js');
const protoLoader = require('@grpc/proto-loader');

const charge = require('./charge');
<<<<<<< HEAD
=======
const {
  maybeInjectCpuStress,
  maybeInjectMemoryLeak,
  recordCharge
} = require('./metrics');
>>>>>>> main

const logger = require('./logger')

class HipsterShopServer {
  constructor(protoRoot, port = HipsterShopServer.PORT) {
    this.port = port;

    this.packages = {
      hipsterShop: this.loadProto(path.join(protoRoot, 'demo.proto')),
      health: this.loadProto(path.join(protoRoot, 'grpc/health/v1/health.proto'))
    };

    this.server = new grpc.Server();
    this.loadAllProtos(protoRoot);
  }

  /**
   * Handler for PaymentService.Charge.
   * @param {*} call  { ChargeRequest }
   * @param {*} callback  fn(err, ChargeResponse)
   */
  static ChargeServiceHandler(call, callback) {
<<<<<<< HEAD
    try {
      logger.info(`PaymentService#Charge invoked with request ${JSON.stringify(call.request)}`);
      const response = charge(call.request);
=======
    let succeeded = false;
    try {
      logger.info(`PaymentService#Charge invoked with request ${JSON.stringify(call.request)}`);

      maybeInjectCpuStress();
      maybeInjectMemoryLeak();

      const failureProbability = Number(process.env.FAULT_PROBABILITY || 1);
      if (!Number.isFinite(failureProbability) || failureProbability < 0 || failureProbability > 1) {
        throw new Error('FAULT_PROBABILITY must be between 0 and 1');
      }
      if (
        process.env.SIMULATE_PAYMENT_FAILURE === 'true'
        && Math.random() < failureProbability
      ) {
        const error = new Error('Injected payment failure');
        error.code = grpc.status.UNAVAILABLE;
        callback(error);
        return;
      }

      const response = charge(call.request);
      succeeded = true;
>>>>>>> main
      callback(null, response);
    } catch (err) {
      console.warn(err);
      callback(err);
<<<<<<< HEAD
=======
    } finally {
      recordCharge(succeeded);
>>>>>>> main
    }
  }

  static CheckHandler(call, callback) {
    callback(null, { status: 'SERVING' });
  }


  listen() {
    const server = this.server 
    const port = this.port
    server.bindAsync(
      `[::]:${port}`,
      grpc.ServerCredentials.createInsecure(),
      function () {
        logger.info(`PaymentService gRPC server started on port ${port}`);
        server.start();
      }
    );
  }

  loadProto(path) {
    const packageDefinition = protoLoader.loadSync(
      path,
      {
        keepCase: true,
        longs: String,
        enums: String,
        defaults: true,
        oneofs: true
      }
    );
    return grpc.loadPackageDefinition(packageDefinition);
  }

  loadAllProtos(protoRoot) {
    const hipsterShopPackage = this.packages.hipsterShop.hipstershop;
    const healthPackage = this.packages.health.grpc.health.v1;

    this.server.addService(
      hipsterShopPackage.PaymentService.service,
      {
        charge: HipsterShopServer.ChargeServiceHandler.bind(this)
      }
    );

    this.server.addService(
      healthPackage.Health.service,
      {
        check: HipsterShopServer.CheckHandler.bind(this)
      }
    );
  }
}

HipsterShopServer.PORT = process.env.PORT;

module.exports = HipsterShopServer;
